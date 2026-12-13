# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""behavior_node: เดินตามคน/วัตถุ และตามหาวัตถุ ด้วย YOLO (ทิศ) + ไลดาร์ (ระยะ)

intent จาก /voice/intent:
  {"action": "follow", "target": "person"}   เดินตามไปเรื่อยๆ จนกว่าจะสั่งหยุด
  {"action": "find",   "target": "bottle"}   หมุนหา -> (ไม่เจอ: เดินไปทางที่โล่งแล้วหมุนหาใหม่) -> เข้าใกล้ -> รายงานผล

ส่งออก:
  cmd_vel_topic (ค่าเริ่มต้น /cmd_vel_follow -> twist_mux priority ต่ำกว่าเสียง/จอย)
  /voice/status  สถานะ + กรอบเป้าหมาย (ให้หน้าเว็บวาด)
  /voice/reply   ข้อความให้หุ่นพูด (เจอ/หาไม่เจอ/คลาดสายตา)

ความปลอดภัย: จำกัดความเร็ว, ไลดาร์เจอของข้างหน้า -> ห้ามเดินหน้า, ภาพ YOLO ขาด -> หยุด,
/voice/stop หรือคำสั่งเคลื่อนที่อื่น -> ยกเลิกทันที, ส่ง zero twist ทุกครั้งที่จบ
"""
import json
import math
import time

import rclpy
from geometry_msgs.msg import Twist
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy
from rclpy.signals import SignalHandlerOptions
from sensor_msgs.msg import LaserScan
from std_msgs.msg import Empty, String

from .follow_control import (
    FollowParams, bearing_from_box, chase_cmd, dist_from_person_box, front_clearance, open_headings, pick_target,
    range_at)
from .intent_schema import BEHAVIOR_ACTIONS, IntentError, validate_intent
from .vision_targets import th_name


class BehaviorNode(Node):
    def __init__(self):
        super().__init__('behavior_node')
        d = FollowParams()
        for k, v in d.__dict__.items():
            self.declare_parameter(k, v)
        self.declare_parameter('cmd_vel_topic', '/cmd_vel_follow')
        self.declare_parameter('scan_topic', '/scan')
        self.declare_parameter('rate', 10.0)
        self.declare_parameter('min_conf', 0.45)
        self.declare_parameter('camera_yaw_offset', 0.0)   # rad กล้องเอียงจากแกนหน้าหุ่น
        self.declare_parameter('lidar_yaw_offset', 0.0)    # rad ไลดาร์หมุนจากแกนหน้าหุ่น
        self.declare_parameter('latency_comp', True)       # ชดเชยมุมที่หมุนไปแล้วระหว่างรอ YOLO
        self.declare_parameter('lost_timeout', 1.5)        # s ไม่เห็นเป้า -> หยุดเดิน แล้วเริ่มมองหา
        self.declare_parameter('follow_search_timeout', 12.0)   # s คลาดสายตานานเกิน -> เลิกตาม
        self.declare_parameter('find_timeout', 90.0)       # s ตามหานานสุด
        self.declare_parameter('scan_step_deg', 35.0)      # หมุนหาทีละกี่องศา (กล้องกว้าง ~60°)
        self.declare_parameter('scan_pause', 1.0)          # s หยุดนิ่งให้ YOLO ดูภาพหลังหมุนแต่ละครั้ง
        self.declare_parameter('scan_speed', 0.5)          # rad/s ความเร็วหมุนตอนมองหา
        self.declare_parameter('detection_timeout', 1.0)   # s ผล YOLO ไม่มาเลย -> หยุดเคลื่อนที่
        self.declare_parameter('zero_repeats', 3)
        # ตามหา: หมุนครบรอบแล้วไม่เจอ -> เดินไปทางที่โล่งที่สุดแล้วหมุนหาใหม่ (ต้องมีไลดาร์)
        self.declare_parameter('explore_moves', 3)          # ย้ายจุดหาได้สูงสุดกี่ครั้ง (0 = ปิด)
        self.declare_parameter('explore_dist', 1.0)         # m ต่อครั้ง
        self.declare_parameter('explore_speed', 0.15)       # m/s
        self.declare_parameter('explore_min_clear', 0.9)    # m ทางต้องโล่งอย่างน้อยเท่านี้ถึงจะไป
        self.declare_parameter('use_det_dist', True)        # ใช้ระยะวัตถุจาก RDK (ไลดาร์) ถ้ามี

        self.p = FollowParams(**{k: float(self.get_parameter(k).value) for k in d.__dict__})
        gp = lambda n: self.get_parameter(n).value  # noqa: E731
        self.pub_cmd = self.create_publisher(Twist, gp('cmd_vel_topic'), 10)
        self.pub_status = self.create_publisher(String, '/voice/status', 10)
        self.pub_reply = self.create_publisher(String, '/voice/reply', 10)
        self.create_subscription(String, '/voice/intent', self._on_intent, 10)
        self.create_subscription(Empty, '/voice/stop', lambda _m: self.stop('stopped', 'สั่งหยุด'), 10)

        self.sub_det = None
        self.sub_scan = None
        self.task = None          # dict สถานะงานปัจจุบัน
        self.scan = None
        self.last_det_t = 0.0     # เวลาที่ได้ผล YOLO ล่าสุด (ไม่ว่าจะเจอเป้าหรือไม่)
        self.cmd = (0.0, 0.0)
        self.create_timer(1.0 / float(gp('rate')), self._tick)
        self.get_logger().info(f'behavior_node พร้อม -> {gp("cmd_vel_topic")} (follow / find)')

    # ------------------------------------------------------------------ เริ่ม/หยุด
    def _on_intent(self, msg):
        try:
            raw = json.loads(msg.data)
        except json.JSONDecodeError:
            return
        action = raw.get('action')
        if action in BEHAVIOR_ACTIONS:
            try:
                it = validate_intent(raw)
            except IntentError as e:
                self.pub_reply.publish(String(data=str(e)))
                return
            self.start(it['action'], it['target'], raw.get('id'))
        elif action not in (None, 'unknown', 'chat', 'goto_object') and self.task is not None:
            # คำสั่งเคลื่อนที่อื่น/หยุด -> เลิกงานนี้ (executor จะทำคำสั่งใหม่เอง)
            self.stop('stopped', 'มีคำสั่งใหม่', speak=False)

    def start(self, action, target, intent_id=None):
        now = time.monotonic()
        self.task = {
            'action': action, 'target': target, 'id': intent_id, 't0': now,
            'phase': 'search', 'box': None, 'img': (640, 480), 'seen_t': 0.0, 'bearing': None,
            'bearing_t': 0.0, 'dist': None, 'turned': 0.0, 'step_left': 0.0, 'pause_until': now + 0.8,
            'lost_since': now, 'yaw_since_det': 0.0, 'announced_lost': False,
            'det_dist': None, 'explore': None, 'explores': 0,
        }
        if self.sub_det is None:     # subscribe = yolo_node เริ่มทำงาน
            self.sub_det = self.create_subscription(String, '/yolo/detections', self._on_det, 1)
        if self.sub_scan is None:
            qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT)
            self.sub_scan = self.create_subscription(LaserScan, self.get_parameter('scan_topic').value,
                                                     self._on_scan, qos)
        self.get_logger().info(f'เริ่ม {action} "{target}"')

    def stop(self, state, reason='', speak=False, reply=None):
        if self.task is None:
            return
        t = self.task
        self.task = None
        self.cmd = (0.0, 0.0)
        for _ in range(max(1, int(self.get_parameter('zero_repeats').value))):
            self.pub_cmd.publish(Twist())
        self._status(state, t, reason=reason)
        if reply:
            self.pub_reply.publish(String(data=reply))
        for attr in ('sub_det', 'sub_scan'):     # เลิก subscribe -> yolo_node หยุดประมวลผล
            sub = getattr(self, attr)
            if sub is not None:
                self.destroy_subscription(sub)
                setattr(self, attr, None)
        self.get_logger().info(f'จบ {t["action"]} "{t["target"]}": {state} {reason}')

    # ------------------------------------------------------------------ ข้อมูลเข้า
    def _on_scan(self, m):
        self.scan = {'angle_min': m.angle_min, 'angle_increment': m.angle_increment,
                     'range_min': m.range_min, 'range_max': m.range_max, 'ranges': list(m.ranges),
                     't': time.monotonic()}

    def _on_det(self, msg):
        t = self.task
        if t is None:
            return
        try:
            r = json.loads(msg.data)
        except json.JSONDecodeError:
            return
        now = time.monotonic()
        self.last_det_t = now
        t['img'] = (r.get('w', 640), r.get('h', 480))
        det = pick_target(r.get('dets', []), t['target'], t['box'],
                          float(self.get_parameter('min_conf').value))
        if det is None:
            t['box'] = None if now - t['seen_t'] > 1.0 else t['box']
            return
        t['box'] = det['box']
        t['conf'] = det['conf']
        # ระยะจาก RDK (yolo_relay รวมไลดาร์กับกรอบให้แล้ว) — เชื่อเฉพาะที่มาจากไลดาร์
        dd = det.get('dist')
        t['det_dist'] = float(dd) if (dd is not None and det.get('dist_src') == 'lidar'
                                      and self.get_parameter('use_det_dist').value) else None
        t['seen_t'] = now
        t['bearing'] = bearing_from_box(det['box'], t['img'][0], self.p.hfov_deg,
                                        float(self.get_parameter('camera_yaw_offset').value))
        # ชดเชยความหน่วง: ระหว่างที่ YOLO ประมวลผล หุ่นหมุนไปแล้ว wz * latency
        latency = float(r.get('ms', 0)) / 1000.0 + 0.05
        if self.get_parameter('latency_comp').value:
            t['bearing'] -= self.cmd[1] * latency
        t['bearing_t'] = now
        t['yaw_since_det'] = 0.0
        if t['announced_lost'] and t['action'] == 'follow':
            self.pub_reply.publish(String(data='เจอแล้วครับ'))
        t['announced_lost'] = False

    # ------------------------------------------------------------------ ควบคุม
    def _tick(self):
        t = self.task
        if t is None:
            return
        now = time.monotonic()
        dt = 1.0 / float(self.get_parameter('rate').value)
        gp = lambda n: self.get_parameter(n).value  # noqa: E731
        lidar_yaw = float(gp('lidar_yaw_offset'))
        scan = self.scan if self.scan and now - self.scan['t'] < 0.6 else None
        front = front_clearance(scan, self.p.safety_cone_deg, lidar_yaw)

        if t['action'] == 'find' and now - t['t0'] > float(gp('find_timeout')):
            self.stop('done', 'หมดเวลา', reply=f'หา{th_name(t["target"])}ไม่เจอครับ')
            return

        # YOLO ไม่ส่งผลเลย (เช่น ปิดกล้อง/yolo_node ตาย) -> หยุดอยู่กับที่ แต่ยังไม่ยกเลิกงาน
        yolo_ok = now - self.last_det_t < float(gp('detection_timeout'))
        visible = t['bearing'] is not None and now - t['seen_t'] < float(gp('lost_timeout'))

        vx = wz = 0.0
        if not yolo_ok:
            t['phase'] = 'wait_yolo'
            if now - t['t0'] > 20.0 and self.last_det_t == 0.0:
                self.stop('error', 'ไม่มีผลจาก YOLO', reply='ไม่ได้รับภาพจากกล้องครับ ตรวจกล้องกับ YOLO ด้วยครับ')
                return
        elif visible:
            t['lost_since'] = None
            t['turned'] = 0.0          # นับรอบการมองหาใหม่ทุกครั้งที่เห็นเป้า
            t['explore'] = None
            bearing = t['bearing'] - t['yaw_since_det']      # มุมปัจจุบันโดยประมาณ (ชดเชยที่หมุนไป)
            dist = self._estimate_dist(t, bearing, scan, lidar_yaw)
            t['dist'] = dist
            if t['action'] == 'follow':
                t['phase'] = 'track'
                vx, wz = chase_cmd(bearing, dist, self.p, self.p.follow_dist, front)
            else:
                t['phase'] = 'approach'
                vx, wz = self._approach(t, bearing, dist, front)
                if t.get('arrived'):
                    dd, name = t.get('dist'), th_name(t['target'])
                    reply = (f'เจอ{name}แล้วครับ ห่างประมาณ {dd:.1f} เมตร' if dd and dd >= 0.6 else
                             f'เจอ{name}แล้ว อยู่ตรงหน้าครับ' if dd else f'เจอ{name}แล้วครับ')
                    self.stop('done', 'เจอแล้ว', reply=reply)
                    return
        else:
            # มองไม่เห็นเป้า
            if t['lost_since'] is None:
                t['lost_since'] = now
            lost_for = now - t['lost_since']
            if t['action'] == 'follow':
                if t['seen_t'] and not t['announced_lost'] and lost_for > 1.0:
                    self.pub_reply.publish(String(data='ไม่เห็นคุณแล้วครับ กำลังมองหา'))
                    t['announced_lost'] = True
                if t['seen_t'] and lost_for > float(gp('follow_search_timeout')):
                    self.stop('done', 'คลาดสายตา', reply='หาไม่เจอครับ หยุดเดินตามแล้ว')
                    return
                if not t['seen_t'] and t['turned'] >= 2 * math.pi:
                    self.stop('done', 'ไม่พบเป้าหมาย', reply=f'มองไม่เห็น{th_name(t["target"])}เลยครับ')
                    return
            elif t['explore'] is None and t['turned'] >= 2 * math.pi and not self._start_explore(t, scan, lidar_yaw):
                self.stop('done', 'หมุนครบรอบแล้ว', reply=f'หา{th_name(t["target"])}ไม่เจอครับ')
                return
            elif t['action'] == 'find' and t.get('near_edge') and lost_for < 3.0:
                # เข้าใกล้จนวัตถุหลุดขอบภาพ (เช่น ของบนโต๊ะเลยขอบบน กล้องอยู่ต่ำ) ตอนอยู่ตรงหน้า = ถึงแล้ว
                self.stop('done', 'เจอแล้ว (หลุดขอบภาพตอนเข้าใกล้)',
                          reply=f'เจอ{th_name(t["target"])}แล้วครับ อยู่ตรงหน้าครับ')
                return
            if t['explore'] is not None:
                t['phase'] = 'explore'
                vx, wz = self._explore_step(t, front, now, dt)
            else:
                t['phase'] = 'search'
                wz = self._search_step(t, now, dt)

        self.cmd = (vx, wz)
        t['turned'] += abs(wz) * dt
        t['yaw_since_det'] += wz * dt
        tw = Twist()
        tw.linear.x, tw.angular.z = float(vx), float(wz)
        self.pub_cmd.publish(tw)
        self._status('running', t, front=front)

    def _estimate_dist(self, t, bearing, scan, lidar_yaw):
        if t['target'] == 'person':
            r = range_at(scan, bearing, 4.0, lidar_yaw) if scan else None
            if r is not None and r < 6.0:
                return r
            return dist_from_person_box(t['box'], t['img'][1], self.p.vfov_deg, self.p.person_height) if t['box'] else None
        # วัตถุอื่น: ไลดาร์อาจยิงข้ามวัตถุเล็กไปโดนผนัง -> ใช้เป็นแค่ขอบบน ไม่ใช้เป็นระยะจริง
        return None

    def _approach(self, t, bearing, dist, front):
        p = self.p
        if t['target'] == 'person':
            vx, wz = chase_cmd(bearing, dist, p, p.approach_dist, front)
            if dist is not None and dist <= p.approach_dist + 0.08 and abs(bearing) < math.radians(8):
                t['arrived'] = True
            return vx, wz
        # วัตถุอื่นที่ RDK วัดระยะด้วยไลดาร์ได้: เข้าหาเร็วตอนไกล ชะลอตอนใกล้ หยุดที่ object_stop_dist
        dd = t.get('det_dist')
        if dd is not None and time.monotonic() - t['seen_t'] < 0.6:
            t['dist'] = dd
            if dd <= p.object_stop_dist + 0.05 and abs(bearing) < math.radians(10):
                t['arrived'] = True
                return 0.0, 0.0
            return chase_cmd(bearing, dd, p, p.object_stop_dist, front, max_lin=p.max_linear)
        # ไม่มีระยะ: เข้าหาช้าๆ จนกรอบสูงเกิน object_stop_frac ของภาพ หรือไลดาร์เจอของข้างหน้า
        box_frac = (t['box'][3] - t['box'][1]) / max(t['img'][1], 1) if t['box'] else 0.0
        # จำไว้ว่ากรอบชิดขอบบน/ล่าง + อยู่ค่อนตรงกลาง: ถ้าหายไปหลังจากนี้ แปลว่าเข้าใกล้จนเลยกรอบภาพ
        if t['box']:
            ih = t['img'][1]
            touch = t['box'][1] < ih * 0.04 or t['box'][3] > ih * 0.96
            # ติด: ตอนเลื่อนออกขอบภาพ กรอบจะหดเหลือแถบบางๆ ก่อนหาย -> จำค่าไว้ตราบที่ยังชิดขอบ
            t['near_edge'] = (abs(bearing) < math.radians(15) and touch and
                              (box_frac > 0.12 or bool(t.get('near_edge'))))
        near = box_frac >= p.object_stop_frac or (t['box'] and t['box'][3] > t['img'][1] * 0.97)
        blocked = front is not None and front < p.safety_front + 0.05
        if (near or blocked) and abs(bearing) < math.radians(10):
            t['arrived'] = True
            return 0.0, 0.0
        vx, wz = chase_cmd(bearing, 10.0, p, 0.0, front, max_lin=p.object_linear)
        return vx, wz

    def _start_explore(self, t, scan, lidar_yaw):
        """หมุนครบรอบแล้วไม่เจอ -> เลือกทางที่โล่งที่สุดแล้วเดินไปดู คืน False ถ้าไปไม่ได้ (ไม่มีไลดาร์/ครบจำนวนครั้ง)"""
        gp = lambda n: self.get_parameter(n).value  # noqa: E731
        if t['action'] != 'find' or t['explores'] >= int(gp('explore_moves')) or scan is None:
            return False
        # ครั้งที่ 2 เป็นต้นไป ไม่ย้อนกลับทางที่เพิ่งมา (ด้านหลัง ±45°)
        heads = open_headings(scan, lidar_yaw, max_back_deg=135.0 if t['explores'] else 180.0)
        need = float(gp('explore_min_clear'))
        heads = [h for h in heads if h[1] >= need]
        if not heads:
            return False
        heading, clear = heads[0]
        t['explores'] += 1
        t['explore'] = {'heading': heading, 'yaw': 0.0, 'moved': 0.0, 'stage': 'turn',
                        'goal': min(float(gp('explore_dist')), clear - 0.5), 't0': time.monotonic()}
        if t['explores'] == 1:
            self.pub_reply.publish(String(data=f'แถวนี้ไม่เห็น{th_name(t["target"])}ครับ ขอเดินไปดูอีกทางนะครับ'))
        self.get_logger().info(f'ตามหา: ย้ายจุดครั้งที่ {t["explores"]} ไปทาง {math.degrees(heading):.0f}° '
                               f'(โล่ง {clear:.1f} m)')
        return True

    def _explore_step(self, t, front, now, dt):
        """หันไปทางที่เลือก -> เดินหน้า explore_dist (หยุดเมื่อข้างหน้ามีของ) -> กลับไปหมุนหา"""
        e = t['explore']
        speed = float(self.get_parameter('scan_speed').value)
        done = now - e['t0'] > 20.0
        vx = wz = 0.0
        if not done and e['stage'] == 'turn':
            left = e['heading'] - e['yaw']
            if abs(left) < math.radians(4):
                e['stage'] = 'drive'
            else:
                wz = math.copysign(min(speed, max(0.25, abs(left) * 1.5)), left)
                e['yaw'] += wz * dt
        if not done and e['stage'] == 'drive':
            blocked = front is None or front < self.p.safety_front + 0.25
            if blocked or e['moved'] >= e['goal']:
                done = True
            else:
                vx = float(self.get_parameter('explore_speed').value)
                e['moved'] += vx * dt
        if done:
            t['explore'] = None
            t['turned'] = 0.0                  # เริ่มหมุนหารอบใหม่ที่จุดนี้
            t['pause_until'] = now + 0.6
            t['step_left'] = 0.0
            return 0.0, 0.0
        return vx, wz

    def _search_step(self, t, now, dt):
        """หมุนทีละ scan_step_deg แล้วหยุดนิ่ง scan_pause ให้ YOLO ดูภาพที่ไม่เบลอ"""
        if now < t['pause_until']:
            return 0.0
        if t['step_left'] <= 0.0:
            t['step_left'] = math.radians(float(self.get_parameter('scan_step_deg').value))
        speed = float(self.get_parameter('scan_speed').value)
        # หันไปทางที่เห็นเป้าครั้งสุดท้าย (ถ้าเคยเห็น) ไม่งั้นหมุนซ้าย
        sign = -1.0 if (t['bearing'] is not None and t['bearing'] < 0) else 1.0
        t['step_left'] -= speed * dt
        if t['step_left'] <= 0.0:
            t['pause_until'] = now + float(self.get_parameter('scan_pause').value)
        return sign * speed

    # ------------------------------------------------------------------ สถานะ
    def _status(self, state, t, **extra):
        name = th_name(t['target'])
        phase_th = {'search': f'กำลังมองหา{name}', 'track': f'กำลังเดินตาม{name}',
                    'approach': f'กำลังเข้าหา{name}', 'wait_yolo': 'รอผลจาก YOLO',
                    'explore': f'ย้ายไปหา{name}อีกทาง (ครั้งที่ {t.get("explores", 0)})'}.get(t['phase'], '')
        dist = t.get('dist')
        desc = phase_th + (f' · {dist:.2f} m' if dist else '')
        data = {'state': state, 'action': t['action'], 'target': t['target'], 'desc': desc,
                'phase': t['phase'], 'id': t.get('id'),
                'target_box': t['box'] if state == 'running' else None,
                'img_w': t['img'][0], 'img_h': t['img'][1],
                'dist': round(dist, 2) if dist else None,
                'bearing_deg': round(math.degrees(t['bearing']), 1) if t['bearing'] is not None else None}
        if t['action'] == 'find' and t['phase'] == 'search':
            data['progress'] = round(min(1.0, t['turned'] / (2 * math.pi)), 3)
        front = extra.pop('front', None)
        if front is not None:
            data['front'] = round(front, 2)
        data.update(extra)
        self.pub_status.publish(String(data=json.dumps(data, ensure_ascii=False)))

    def shutdown(self):
        self.stop('stopped', 'ปิด node')


def main(args=None):
    rclpy.init(args=args, signal_handler_options=SignalHandlerOptions.NO)   # ให้ส่ง zero twist ได้ตอน Ctrl+C
    node = BehaviorNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        try:
            node.shutdown()
        except Exception:  # noqa: BLE001
            pass
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
