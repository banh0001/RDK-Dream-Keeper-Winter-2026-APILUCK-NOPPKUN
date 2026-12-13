# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""object_memory_node: จำตำแหน่งวัตถุที่กล้องเห็น (YOLO) ลงบนแผนที่ แยกไฟล์ตามแผนที่

ทำงานเฉพาะตอนหุ่นรู้ตำแหน่งบนแผนที่ (โหมดสร้างแผนที่/นำทางพร้อม) — ตอนนั้นจะ subscribe /yolo/detections
ซึ่งทำให้ yolo_node ประมวลผลภาพ (ใช้ CPU ~1 core ที่ 4 fps); ปิดได้จากหน้าเว็บ

รับ   /yolo/detections (String JSON), /scan, /odom, TF map->base_footprint->ไลดาร์, /nav/state
สั่ง  /objects/cmd  {"op":"enable","on":true|false} | {"op":"delete","id":3} | {"op":"clear"}
ส่ง   /objects/state (String JSON, latched)  {"enabled","active","map","objects":[{id,cls,th,x,y,hits,last}]}
ไฟล์  <maps_dir>/<แผนที่>.objects.json
"""
import json
import math
import os
import time

import rclpy
from nav_msgs.msg import Odometry
from rclpy.duration import Duration
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rclpy.time import Time
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String
from tf2_ros import Buffer, TransformException, TransformListener

from .object_memory import ObjectStore, bearing_of, choose_range, lidar_range, size_range


def _yaw(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))


class ObjectMemoryNode(Node):
    def __init__(self):
        super().__init__('object_memory_node')
        p = self.declare_parameter
        p('enabled', True)
        p('maps_dir', '~/maps')
        p('map_frame', 'map')
        p('base_frame', 'base_footprint')
        p('scan_topic', '/scan')
        p('odom_topic', '/odom')
        p('hfov_deg', 60.0)
        p('vfov_deg', 46.0)
        p('camera_yaw_offset', 0.0)
        p('min_conf', 0.5)
        p('max_range', 4.0)
        p('max_turn_rate', 0.5)        # rad/s หมุนเร็วกว่านี้ ภาพกับ TF ไม่ตรงกัน -> ไม่บันทึก
        p('merge_dist', 0.6)
        p('min_hits', 2)
        p('ignore_classes', ['person'])   # คนเดินไปมา จำตำแหน่งไม่มีประโยชน์
        gp = lambda n: self.get_parameter(n).value  # noqa: E731
        self.enabled = bool(gp('enabled'))
        self.maps_dir = os.path.expanduser(gp('maps_dir'))
        self.map_frame, self.base_frame = gp('map_frame'), gp('base_frame')
        self.hfov, self.vfov, self.cam_yaw = gp('hfov_deg'), gp('vfov_deg'), gp('camera_yaw_offset')
        self.min_conf, self.max_range, self.max_turn = gp('min_conf'), gp('max_range'), gp('max_turn_rate')
        self.ignore = set(gp('ignore_classes'))
        self.store = ObjectStore(gp('merge_dist'), gp('min_hits'))

        self.nav = {}
        self.key = None          # แผนที่ที่ใช้อยู่ ('' = แผนที่ใหม่ที่ยังไม่บันทึก)
        self.prev_mode = None
        self.dirty = False
        self.active = False
        self.points, self.points_t = [], 0.0
        self.wz = 0.0
        self.sub_det = self.sub_scan = None
        self.stats = {'seen': 0, 'used': 0}

        self.tf = Buffer(cache_time=Duration(seconds=10))
        self.tf_listener = TransformListener(self.tf, self)
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE)
        self.pub = self.create_publisher(String, '/objects/state', latched)
        self.create_subscription(String, '/nav/state', self._on_nav, 10)
        self.create_subscription(String, '/objects/cmd', self._on_cmd, 10)
        self.create_subscription(Odometry, gp('odom_topic'), self._on_odom, 10)
        self.create_timer(1.0, self._tick)
        self._last_pub = ''
        self.get_logger().info(f'object_memory_node: maps_dir={self.maps_dir} enabled={self.enabled}')

    # ------------------------------------------------------------ แผนที่ / ไฟล์
    def _file(self, key):
        return os.path.join(self.maps_dir, f'{key}.objects.json') if key else None

    def _load(self, key):
        self.store.load([])
        path = self._file(key)
        if path and os.path.isfile(path):
            try:
                with open(path, encoding='utf-8') as f:
                    self.store.load(json.load(f).get('objects', []))
                self.get_logger().info(f'โหลดวัตถุ {len(self.store.objects)} ชิ้นจาก {path}')
            except (OSError, ValueError) as e:
                self.get_logger().warning(f'อ่าน {path} ไม่ได้: {e}')

    def _save(self):
        path = self._file(self.key)
        if not path or not self.dirty:
            return
        try:
            os.makedirs(self.maps_dir, exist_ok=True)
            tmp = path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump({'frame': self.map_frame, 'objects': self.store.objects}, f, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
            self.dirty = False
        except OSError as e:
            self.get_logger().warning(f'บันทึก {path} ไม่ได้: {e}')

    def _on_nav(self, msg):
        try:
            self.nav = json.loads(msg.data)
        except ValueError:
            return
        mode, stack = self.nav.get('mode'), self.nav.get('stack')
        if mode == 'navigation' or stack == 'external':
            key = self.nav.get('map') or ''
        elif mode == 'mapping':
            # แผนที่ใหม่: เก็บในหน่วยความจำก่อน บันทึกแผนที่แล้ว (session_map) จึงเขียนไฟล์ชื่อนั้น
            key = self.nav.get('session_map') or ''
        else:
            key = None
        new_session = mode == 'mapping' and self.prev_mode != 'mapping'
        self.prev_mode = mode
        if key != self.key or new_session:
            # ระหว่างสร้างแผนที่แล้วกดบันทึก (ได้ชื่อ) = แผนที่เดิม frame เดิม -> ย้ายของที่จำไว้ไปไฟล์ชื่อนั้น
            carry = mode == 'mapping' and not new_session
            if not carry:
                self._save()
                if key:
                    self._load(key)
                else:
                    self.store.load([])
            self.key = key
            if carry and key:
                self.dirty = True
                self._save()
        self._update_active()

    def _on_cmd(self, msg):
        try:
            cmd = json.loads(msg.data)
        except ValueError:
            return
        op = cmd.get('op')
        if op == 'enable':
            self.enabled = bool(cmd.get('on'))
        elif op == 'delete':
            self.dirty |= bool(self.store.remove(obj_id=cmd.get('id'), cls=cmd.get('cls')))
        elif op == 'clear':
            self.store.load([])
            self.dirty = True
        self._update_active()
        self._save()
        self._publish(force=True)

    # ------------------------------------------------------------ เปิด/ปิดการรับภาพ
    def _update_active(self):
        stack = self.nav.get('stack')
        want = self.enabled and self.key is not None and stack in ('ready', 'external')
        if want == self.active:
            return
        self.active = want
        if want:
            qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT)
            self.sub_det = self.create_subscription(String, '/yolo/detections', self._on_det, 2)
            self.sub_scan = self.create_subscription(LaserScan, self.get_parameter('scan_topic').value,
                                                     self._on_scan, qos)
            self.get_logger().info('เริ่มจำตำแหน่งวัตถุ (เปิด YOLO)')
        else:
            for s in (self.sub_det, self.sub_scan):
                if s is not None:
                    self.destroy_subscription(s)
            self.sub_det = self.sub_scan = None
            self.get_logger().info('หยุดจำตำแหน่งวัตถุ')
        self._publish(force=True)

    # ------------------------------------------------------------ เซนเซอร์
    def _on_odom(self, m):
        self.wz = m.twist.twist.angular.z

    def _on_scan(self, m):
        """แปลงจุดไลดาร์เป็นเฟรมหุ่น (ใช้ TF จริง: ไลดาร์บาง URDF ติดกลับหัว/หมุน 180°)"""
        try:
            t = self.tf.lookup_transform(self.base_frame, m.header.frame_id, Time())
        except TransformException:
            return
        tx, ty, yaw = t.transform.translation.x, t.transform.translation.y, _yaw(t.transform.rotation)
        c, s = math.cos(yaw), math.sin(yaw)
        pts = []
        a = m.angle_min
        for r in m.ranges:
            if m.range_min < r < m.range_max and math.isfinite(r):
                lx, ly = r * math.cos(a), r * math.sin(a)
                pts.append((tx + c * lx - s * ly, ty + s * lx + c * ly))
            a += m.angle_increment
        self.points, self.points_t = pts, time.monotonic()

    def _on_det(self, msg):
        if abs(self.wz) > self.max_turn:
            return
        try:
            d = json.loads(msg.data)
        except ValueError:
            return
        dets = [x for x in d.get('dets', []) if x.get('conf', 0) >= self.min_conf and x.get('name') not in self.ignore]
        if not dets:
            return
        stamp = d.get('stamp') or 0.0
        try:
            tf = self.tf.lookup_transform(self.map_frame, self.base_frame,
                                          Time(seconds=stamp) if stamp else Time(), timeout=Duration(seconds=0.05))
        except TransformException:
            try:     # stamp ของกล้องกับ TF อาจเหลื่อมกันเล็กน้อย -> ใช้ล่าสุด (หุ่นหมุนช้าอยู่แล้ว)
                tf = self.tf.lookup_transform(self.map_frame, self.base_frame, Time())
            except TransformException:
                return
        rx, ry, ryaw = tf.transform.translation.x, tf.transform.translation.y, _yaw(tf.transform.rotation)
        points = self.points if time.monotonic() - self.points_t < 0.5 else []
        w, h = d.get('w', 640), d.get('h', 480)
        for det in dets:
            self.stats['seen'] += 1
            box = det['box']
            b = bearing_of(box, w, self.hfov, self.cam_yaw)
            got = choose_range(lidar_range(points, b) if points else None,
                               size_range(box, h, self.vfov, det['name']), self.max_range)
            if got is None:
                continue
            r, _src, weight = got
            x = rx + r * math.cos(ryaw + b)
            y = ry + r * math.sin(ryaw + b)
            o = self.store.add(det['name'], det.get('th', det['name']), x, y, det['conf'], weight)
            self.stats['used'] += 1
            self.dirty = True
            if o['hits'] == self.store.min_hits:
                self.get_logger().info(f'จำ{o["th"]} ได้ที่ ({o["x"]:.2f}, {o["y"]:.2f})')

    # ------------------------------------------------------------ ส่งสถานะ
    def _tick(self):
        self.store.prune(max_age=120.0)
        self._save()
        self._publish()

    def _publish(self, force=False):
        objs = [{'id': o['id'], 'cls': o['cls'], 'th': o['th'], 'x': round(o['x'], 2), 'y': round(o['y'], 2),
                 'hits': o['hits'], 'last': round(o['last'])} for o in self.store.confirmed()]
        state = {'enabled': self.enabled, 'active': self.active, 'map': self.key, 'objects': objs,
                 'frame': self.map_frame}
        data = json.dumps(state, ensure_ascii=False, sort_keys=True)
        if force or data != self._last_pub:
            self._last_pub = data
            self.pub.publish(String(data=data))

    def destroy_node(self):
        self._save()
        super().destroy_node()


def main():
    rclpy.init()
    node = ObjectMemoryNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
