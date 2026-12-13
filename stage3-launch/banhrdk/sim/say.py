#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""ส่งประโยคเข้า /voice/text เหมือนพูดใส่ไมค์ แล้วพิมพ์คำตอบของหุ่น (/voice/reply) + สถานะนำทาง

  say.py "ไปหาโต๊ะ"            # รอคำตอบ 4 วินาที
  say.py -w 60 "ไปหาโต๊ะ"      # รอจนถึง (หรือ 60 วินาที) แล้วบอกระยะจากตำแหน่งจริง
"""
import argparse
import json
import math
import time

import rclpy
from geometry_msgs.msg import PoseStamped
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import String


class Say(Node):
    def __init__(self):
        super().__init__('say_cli')
        self.replies, self.nav, self.gt = [], None, None
        self.pub = self.create_publisher(String, '/voice/text', 10)
        self.create_subscription(String, '/voice/reply', lambda m: self.replies.append((time.monotonic(), m.data)), 10)
        self.create_subscription(String, '/nav/state', self._nav, QoSProfile(
            depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.create_subscription(PoseStamped, '/sim/ground_truth', self._gt, 10)

    def _nav(self, m):
        try:
            self.nav = json.loads(m.data)
        except ValueError:
            pass

    def _gt(self, m):
        self.gt = (m.pose.position.x, m.pose.position.y)

    def spin_for(self, sec, until=None):
        end = time.monotonic() + sec
        while time.monotonic() < end and rclpy.ok():
            rclpy.spin_once(self, timeout_sec=0.05)
            if until and until():
                return True
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('text', nargs='*')
    ap.add_argument('-s', '--status', action='store_true', help='ดูสถานะอย่างเดียว ไม่ส่งข้อความ')
    ap.add_argument('-w', '--wait', type=float, default=4.0, help='วินาทีที่รอคำตอบ/รอถึงเป้าหมาย')
    a = ap.parse_args()
    text = ' '.join(a.text)
    rclpy.init()
    n = Say()
    if a.status or not text:
        n.spin_for(3.0, until=lambda: n.nav is not None and n.gt is not None)
        nav = n.nav or {}
        print(f'[โหมด {nav.get("mode")} · {nav.get("stack")} · เป้าหมาย {nav.get("goal_state")} · '
              f'จุด: {", ".join(nav.get("waypoints") or {}) or "-"} · หุ่นบนแผนที่ {nav.get("robot")} · '
              f'ตำแหน่งจริง {n.gt} · {nav.get("message") or ""}]')
        return
    n.spin_for(6.0, until=lambda: n.pub.get_subscription_count() > 0 and n.nav is not None)
    n.spin_for(0.5)
    if n.pub.get_subscription_count() == 0:
        print('⚠ ไม่มี intent_node ฟังอยู่ — เปิด ~/banhrdk/sim/sim_nav.sh ก่อน (ROS_DOMAIN_ID ต้องตรงกัน)')
    t0 = time.monotonic()
    n.pub.publish(String(data=text))
    print(f'🗣  {text}')
    goal_seen = [False]

    def done():
        nav = n.nav or {}
        if nav.get('goal'):
            goal_seen[0] = True
        return goal_seen[0] and not nav.get('goal') and time.monotonic() - t0 > 1.0
    n.spin_for(a.wait, until=done if a.wait > 6 else None)
    n.spin_for(0.8)
    for t, r in n.replies:
        if t >= t0:
            print(f'🤖 {r}')
    nav = n.nav or {}
    wp = nav.get('waypoints') or {}
    print(f'   [โหมด {nav.get("mode")} · {nav.get("stack")} · เป้าหมาย {nav.get("goal_state")} · '
          f'จุด: {", ".join(wp) or "-"} · หุ่นบนแผนที่ {nav.get("robot")}]')
    n.destroy_node()
    rclpy.shutdown()


if __name__ == '__main__':
    main()
