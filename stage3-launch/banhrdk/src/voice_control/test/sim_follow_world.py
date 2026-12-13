#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""โลกจำลองสำหรับทดสอบ behavior_node แบบ closed-loop (ไม่ต้องมีหุ่น/กล้องจริง)

- อินทิเกรตท่าทางหุ่นจาก /cmd_vel (ทางออกของ twist_mux)
- คนเสมือนเดินตามเส้นทาง, ขวดวางบนโต๊ะ (ไลดาร์มองไม่เห็นเพราะอยู่สูงกว่าระนาบไลดาร์)
- ส่ง /yolo/detections ปลอม (กล้อง hfov 60°, 640x480, หน่วง 0.25 s, 4 Hz) และ /scan (raycast)
- บันทึก CSV: t, หุ่น x y yaw, คน x y, ระยะหุ่น-คน, ระยะหุ่น-ขวด

ใช้:  python3 sim_follow_world.py <out.csv> [person_path: static|walk] [duration_s]
"""
import csv
import json
import math
import random
import sys
import time
from collections import deque

import rclpy
from geometry_msgs.msg import Twist
from rclpy.node import Node
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String

W, H, HFOV, VFOV = 640, 480, math.radians(60), math.radians(46)
FX = (W / 2) / math.tan(HFOV / 2)
FY = (H / 2) / math.tan(VFOV / 2)
CAM_H = 0.25           # ความสูงกล้อง (m)
WALLS = [(-3, -3, 3, -3), (3, -3, 3, 3), (3, 3, -3, 3), (-3, 3, -3, -3)]
BOTTLE = (-1.6, 1.9, 0.75, 0.25)     # x, y, ความสูงโต๊ะ, ความสูงขวด


class SimWorld(Node):
    def __init__(self, out, path, duration):
        super().__init__('sim_follow_world')
        self.pose = [0.0, 0.0, 0.0]
        self.cmd = (0.0, 0.0, 0.0)
        self.cmd_t = 0.0
        self.path = path
        self.t0 = time.monotonic()
        self.duration = duration
        self.pending = deque()           # ผล YOLO ที่รอส่ง (จำลองความหน่วง)
        self.create_subscription(Twist, '/cmd_vel', self._on_cmd, 10)
        self.pub_det = self.create_publisher(String, '/yolo/detections', 1)
        self.pub_scan = self.create_publisher(LaserScan, '/scan', 1)
        self.create_timer(0.02, self._step)
        self.create_timer(0.25, self._camera)
        self.create_timer(0.14, self._lidar)
        self.f = open(out, 'w', newline='')
        self.w = csv.writer(self.f)
        self.w.writerow(['t', 'rx', 'ry', 'ryaw', 'px', 'py', 'd_person', 'd_bottle', 'vx', 'wz'])
        self.create_timer(0.2, self._log)

    def person(self, t):
        if self.path == 'static':
            return 2.0, 1.0
        # เดินช้าๆ (~0.2 m/s) เป็นรูปตัว L แล้วหยุด
        if t < 6:
            return 2.0, 1.0
        if t < 16:
            return 2.0 - 0.2 * (t - 6), 1.0           # เดินไปทางซ้าย (-x) 2 m
        if t < 26:
            return 0.0, 1.0 - 0.2 * (t - 16)          # เดินลง (-y) 2 m
        return 0.0, -1.0

    def _on_cmd(self, m):
        self.cmd = (m.linear.x, m.linear.y, m.angular.z)
        self.cmd_t = time.monotonic()

    def _step(self):
        now = time.monotonic()
        if now - self.t0 > self.duration:
            self.f.close()
            rclpy.shutdown()
            return
        vx, vy, wz = self.cmd if now - self.cmd_t < 0.5 else (0.0, 0.0, 0.0)
        x, y, yaw = self.pose
        dt = 0.02
        self.pose = [x + (vx * math.cos(yaw) - vy * math.sin(yaw)) * dt,
                     y + (vx * math.sin(yaw) + vy * math.cos(yaw)) * dt, yaw + wz * dt]
        # ส่งผล YOLO ที่ "ประมวลผลเสร็จ" แล้ว
        while self.pending and self.pending[0][0] <= now:
            self.pub_det.publish(self.pending.popleft()[1])

    def _rel(self, px, py):
        x, y, yaw = self.pose
        dx, dy = px - x, py - y
        d = math.hypot(dx, dy)
        b = math.atan2(dy, dx) - yaw
        return d, math.atan2(math.sin(b), math.cos(b))

    def _box(self, d, b, z_bottom, z_top, width):
        if abs(b) > HFOV / 2 or d < 0.2 or d > 8:
            return None
        x_fwd = d * math.cos(b)
        cx = W / 2 - FX * math.tan(b)
        half_w = FX * width / 2 / x_fwd
        y_top = H / 2 - FY * (z_top - CAM_H) / x_fwd
        y_bot = H / 2 - FY * (z_bottom - CAM_H) / x_fwd
        box = [cx - half_w, y_top, cx + half_w, y_bot]
        box = [max(0, min(W, box[0])), max(0, min(H, box[1])), max(0, min(W, box[2])), max(0, min(H, box[3]))]
        if box[2] - box[0] < 4 or box[3] - box[1] < 4:
            return None
        return [round(v + random.gauss(0, 2), 1) for v in box]

    def _camera(self):
        t = time.monotonic() - self.t0
        dets = []
        pd, pb = self._rel(*self.person(t))
        box = self._box(pd, pb, 0.0, 1.65, 0.45)
        if box:
            dets.append({'cls': 0, 'name': 'person', 'th': 'คน', 'conf': 0.88, 'box': box})
        bd, bb = self._rel(BOTTLE[0], BOTTLE[1])
        box = self._box(bd, bb, BOTTLE[2], BOTTLE[2] + BOTTLE[3], 0.08)
        if box:
            dets.append({'cls': 39, 'name': 'bottle', 'th': 'ขวด', 'conf': 0.7, 'box': box})
        # หมุนเร็ว -> ภาพเบลอ YOLO พลาดบ่อย (เหมือนจริง)
        if abs(self.cmd[2]) > 0.4 and random.random() < 0.5:
            dets = []
        msg = String(data=json.dumps({'stamp': 0, 'w': W, 'h': H, 'ms': 250, 'dets': dets}))
        self.pending.append((time.monotonic() + 0.25, msg))

    def _lidar(self):
        t = time.monotonic() - self.t0
        x, y, yaw = self.pose
        lx, ly = x + 0.083 * math.cos(yaw), y + 0.083 * math.sin(yaw)
        px, py = self.person(t)
        n = 720
        m = LaserScan()
        m.header.frame_id = 'laser'
        m.angle_min, m.angle_max = -math.pi, math.pi
        m.angle_increment = 2 * math.pi / n
        m.range_min, m.range_max = 0.05, 12.0
        rs = []
        for i in range(n):
            a = yaw + m.angle_min + i * m.angle_increment
            dx, dy = math.cos(a), math.sin(a)
            best = 12.0
            for x1, y1, x2, y2 in WALLS:
                ex, ey = x2 - x1, y2 - y1
                den = dx * ey - dy * ex
                if abs(den) < 1e-9:
                    continue
                tt = ((x1 - lx) * ey - (y1 - ly) * ex) / den
                u = ((x1 - lx) * dy - (y1 - ly) * dx) / den
                if tt > 0 and 0 <= u <= 1:
                    best = min(best, tt)
            # คน = ทรงกระบอกรัศมี 0.18 m (ขา/ลำตัวที่ระดับไลดาร์)
            fx, fy = px - lx, py - ly
            proj = fx * dx + fy * dy
            perp2 = fx * fx + fy * fy - proj * proj
            if proj > 0 and perp2 < 0.18 ** 2:
                best = min(best, proj - math.sqrt(0.18 ** 2 - perp2))
            rs.append(best + random.gauss(0, 0.005))
        m.ranges = rs
        self.pub_scan.publish(m)

    def _log(self):
        t = time.monotonic() - self.t0
        px, py = self.person(t)
        x, y, yaw = self.pose
        self.w.writerow([round(t, 2), round(x, 3), round(y, 3), round(yaw, 3), px, py,
                         round(math.hypot(px - x, py - y), 3),
                         round(math.hypot(BOTTLE[0] - x, BOTTLE[1] - y), 3),
                         round(self.cmd[0], 3), round(self.cmd[2], 3)])


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else 'sim.csv'
    path = sys.argv[2] if len(sys.argv) > 2 else 'walk'
    duration = float(sys.argv[3]) if len(sys.argv) > 3 else 40.0
    rclpy.init()
    node = SimWorld(out, path, duration)
    try:
        rclpy.spin(node)
    except Exception:  # noqa: BLE001
        pass


if __name__ == '__main__':
    main()
