#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""โลกจำลอง closed-loop สำหรับทดสอบ "ตามหา" ของ behavior_node (ไม่ต้องมีหุ่นจริง)

ทางเดินยาวตามแกน x (กว้าง 2.4 m ยาว 7 m) หุ่นเริ่มที่ (0,0) หันไปทางผนัง (+y)
ขวดวางบนพื้นที่ (4.6, 0.3) — ไกลเกินระยะที่กล้องตรวจจับได้ (DETECT_RANGE) จากจุดเริ่ม
=> หมุนครบรอบจะไม่เจอ ต้อง "ย้ายจุดหา" ไปตามทางที่โล่ง แล้วเจอ -> เข้าหาด้วยระยะไลดาร์ -> หยุด

ส่ง /scan (raycast ผนัง + ขวด), /yolo/detections ปลอมแบบ yolo_relay ของ RDK (มี dist จากกล้อง, dist_src=lidar)
อินทิเกรต /cmd_vel_follow เป็นท่าทางหุ่น แล้วพิมพ์ผลเป็น JSON บรรทัดสุดท้าย

ใช้:  python3 sim_find_world.py [timeout_s]
"""
import json
import math
import sys
import time

import rclpy
from geometry_msgs.msg import Twist
from rclpy.node import Node
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String

W, H, HFOV = 640, 480, math.radians(60)
FX = (W / 2) / math.tan(HFOV / 2)
CAM_X = 0.229                      # กล้องอยู่หน้าหุ่น (ตาม URDF RDK 2026-12-03)
LIDAR_X = 0.083
DETECT_RANGE = 3.0                 # m ไกลกว่านี้ YOLO ไม่เห็นขวด (กรอบเล็กเกิน)
WALLS = [(-1.0, -1.2, 6.0, -1.2), (6.0, -1.2, 6.0, 1.2), (6.0, 1.2, -1.0, 1.2), (-1.0, 1.2, -1.0, -1.2)]
BOTTLE = (4.6, 0.3, 0.04)          # x, y, รัศมี (อยู่บนพื้น สูงพอให้ไลดาร์เห็น)


def ray_seg(ox, oy, dx, dy, x1, y1, x2, y2):
    ex, ey = x2 - x1, y2 - y1
    den = dx * ey - dy * ex
    if abs(den) < 1e-12:
        return None
    t = ((x1 - ox) * ey - (y1 - oy) * ex) / den
    u = ((x1 - ox) * dy - (y1 - oy) * dx) / den
    return t if t > 0 and 0 <= u <= 1 else None


def ray_circle(ox, oy, dx, dy, cx, cy, r):
    fx, fy = ox - cx, oy - cy
    b = fx * dx + fy * dy
    c = fx * fx + fy * fy - r * r
    disc = b * b - c
    if disc < 0:
        return None
    t = -b - math.sqrt(disc)
    return t if t > 0 else None


class SimFind(Node):
    def __init__(self, timeout):
        super().__init__('sim_find_world')
        self.pose = [0.0, 0.0, math.pi / 2]
        self.cmd = (0.0, 0.0)
        self.timeout = timeout
        self.t0 = time.monotonic()
        self.replies, self.phases, self.explores = [], [], 0
        self.result = None
        self.max_speed = 0.0
        self.min_wall = 9.0
        self.create_subscription(Twist, '/cmd_vel_follow', self._on_cmd, 10)
        self.create_subscription(String, '/voice/reply', lambda m: self.replies.append(m.data), 10)
        self.create_subscription(String, '/voice/status', self._on_status, 10)
        self.pub_scan = self.create_publisher(LaserScan, '/scan', 5)
        self.pub_det = self.create_publisher(String, '/yolo/detections', 5)
        self.pub_intent = self.create_publisher(String, '/voice/intent', 10)
        self.create_timer(0.02, self._step)
        self.create_timer(0.1, self._lidar)
        self.create_timer(0.125, self._camera)          # 8 fps เหมือน BPU
        self.create_timer(1.5, self._send_intent_once)
        self.sent = False

    def _send_intent_once(self):
        if not self.sent:
            self.sent = True
            self.pub_intent.publish(String(data=json.dumps({'action': 'find', 'target': 'bottle', 'id': 1})))

    def _on_cmd(self, m):
        self.cmd = (m.linear.x, m.angular.z)

    def _on_status(self, m):
        st = json.loads(m.data)
        ph = st.get('phase')
        if ph and (not self.phases or self.phases[-1] != ph):
            self.phases.append(ph)
            if ph == 'explore':
                self.explores += 1
        if st.get('state') in ('done', 'error', 'stopped') and self.result is None:
            self.result = st

    def _step(self):
        dt = 0.02
        x, y, th = self.pose
        vx, wz = self.cmd
        self.max_speed = max(self.max_speed, abs(vx))
        self.pose = [x + vx * math.cos(th) * dt, y + vx * math.sin(th) * dt, th + wz * dt]
        self.min_wall = min(self.min_wall, 1.2 - abs(self.pose[1]), 6.0 - self.pose[0], self.pose[0] + 1.0)

    def _sensor_origin(self, off):
        x, y, th = self.pose
        return x + off * math.cos(th), y + off * math.sin(th), th

    def _lidar(self):
        ox, oy, th = self._sensor_origin(LIDAR_X)
        n = 360
        ranges = []
        for i in range(n):
            a = th - math.pi + i * 2 * math.pi / n
            dx, dy = math.cos(a), math.sin(a)
            hits = [ray_seg(ox, oy, dx, dy, *w) for w in WALLS] + [ray_circle(ox, oy, dx, dy, *BOTTLE)]
            ranges.append(min([h for h in hits if h is not None] or [12.0]))
        m = LaserScan()
        m.header.frame_id = 'laser'
        m.header.stamp = self.get_clock().now().to_msg()
        m.angle_min, m.angle_max = -math.pi, math.pi - 2 * math.pi / n
        m.angle_increment = 2 * math.pi / n
        m.range_min, m.range_max = 0.05, 12.0
        m.ranges = ranges
        self.pub_scan.publish(m)

    def _camera(self):
        ox, oy, th = self._sensor_origin(CAM_X)
        bx, by, _r = BOTTLE
        dx, dy = bx - ox, by - oy
        dist = math.hypot(dx, dy)
        bearing = math.atan2(math.sin(math.atan2(dy, dx) - th), math.cos(math.atan2(dy, dx) - th))
        dets = []
        # หุ่นหมุนเร็ว -> ภาพเบลอ ตรวจไม่เจอ
        if dist < DETECT_RANGE and abs(bearing) < HFOV / 2 - 0.02 and abs(self.cmd[1]) < 0.6:
            u = W / 2 - FX * math.tan(bearing)
            hpx = min(H, 0.25 * 400 / max(dist, 0.1))         # ขวดสูง 25 ซม.
            wpx = hpx * 0.35
            box = [u - wpx / 2, H / 2 - hpx / 3, u + wpx / 2, H / 2 + hpx * 2 / 3]
            box = [max(0, box[0]), max(0, box[1]), min(W, box[2]), min(H, box[3])]
            dets.append({'cls': 39, 'name': 'bottle', 'th': 'ขวด', 'conf': 0.8, 'box': box,
                         'dist': round(dist, 2), 'dist_src': 'lidar', 'bearing': round(bearing, 3)})
        self.pub_det.publish(String(data=json.dumps({'w': W, 'h': H, 'ms': 25, 'dets': dets})))

    def done(self):
        return self.result is not None or time.monotonic() - self.t0 > self.timeout


def main():
    timeout = float(sys.argv[1]) if len(sys.argv) > 1 else 170.0
    rclpy.init()
    node = SimFind(timeout)
    try:
        while rclpy.ok() and not node.done():
            rclpy.spin_once(node, timeout_sec=0.05)
        t_end = time.monotonic() + 1.0          # เก็บ reply สุดท้าย
        while time.monotonic() < t_end:
            rclpy.spin_once(node, timeout_sec=0.05)
    finally:
        x, y, th = node.pose
        cx, cy = x + CAM_X * math.cos(th), y + CAM_X * math.sin(th)
        out = {'state': (node.result or {}).get('state'), 'seconds': round(time.monotonic() - node.t0, 1),
               'pose': [round(x, 2), round(y, 2), round(math.degrees(th) % 360, 1)],
               'cam_to_bottle': round(math.hypot(BOTTLE[0] - cx, BOTTLE[1] - cy), 2),
               'explores': node.explores, 'phases': node.phases, 'replies': node.replies,
               'max_speed': round(node.max_speed, 3), 'min_wall_clearance': round(node.min_wall, 2)}
        print(json.dumps(out, ensure_ascii=False))
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
