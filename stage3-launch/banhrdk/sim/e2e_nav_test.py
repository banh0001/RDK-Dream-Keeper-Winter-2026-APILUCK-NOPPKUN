#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""ทดสอบอัตโนมัติทั้งลูปในบ้านจำลอง (ต้องเปิด sim_nav.sh ไว้ก่อน, ไม่ใช้ --map)

  1. "สร้างแผนที่" (ถ้ายังไม่ได้เปิด)
  2. ขับไปข้างโต๊ะ (เหมือนใช้จอย: /cmd_vel_key) -> "ตรงนี้คือโต๊ะ"
  3. "ตรงนี้คือโต๊ะ" ซ้ำ -> ต้องถามก่อน -> "ไม่"
  4. ขับเข้าห้องนอน -> "ตรงนี้คือห้องนอน" -> "มีจุดอะไรบ้าง"
  5. "ไปหาโต๊ะ" -> Nav2 พาไป -> วัดระยะจากตำแหน่งจริงที่บันทึกไว้ (ผ่านถ้า <= 0.2 m)
  6. "ไปห้องนอน" แล้ว "หยุด" กลางทาง -> หุ่นต้องหยุดภายใน 1 วินาที
  7. "บันทึกแผนที่ชื่อ บ้านจำลอง"

  --lang en / zh  = พูดทั้งลูปเป็นภาษาอังกฤษ / จีน ("this is the table", "去卧室", "停" ...)
"""
import json
import math
import sys
import time

import rclpy
from geometry_msgs.msg import PoseStamped, Twist
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import String

TOL = 0.2

# คำพูดแต่ละขั้น และชื่อจุด/แผนที่ ของแต่ละภาษา (คำตอบใน /voice/reply ยังเป็นไทยเสมอ — แปลตอนแสดง/พูด)
PHRASES = {
    'th': dict(start='เริ่มสร้างแผนที่', mark_table='ตรงนี้คือโต๊ะ', no='ไม่', mark_bed='บันทึกจุดนี้ว่าห้องนอน',
               list='มีจุดอะไรบ้าง', go_table='ไปหาโต๊ะ', go_bed='ไปห้องนอน', stop='หยุด',
               save='บันทึกแผนที่ชื่อ บ้านจำลอง', yes='ใช่', table='โต๊ะ', bed='ห้องนอน', map='บ้านจำลอง'),
    'en': dict(start='Start mapping', mark_table='This is the table', no='No', mark_bed='Mark this spot as bedroom',
               list='What places do you know?', go_table='Go to the table', go_bed='take me to bedroom', stop='Stop!',
               save='Save the map as house', yes='Yes', table='table', bed='bedroom', map='house'),
    'zh': dict(start='开始建图', mark_table='这里是桌子', no='不', mark_bed='把这里记为卧室', list='有哪些地方',
               go_table='去桌子', go_bed='带我去卧室', stop='停', save='保存地图为房子', yes='是',
               table='桌子', bed='卧室', map='房子'),
}


class E2E(Node):
    def __init__(self):
        super().__init__('e2e_nav_test')
        self.nav, self.gt, self.replies = {}, None, []
        self.gt_hist = []
        self.pub_text = self.create_publisher(String, '/voice/text', 10)
        self.pub_key = self.create_publisher(Twist, '/cmd_vel_key', 10)
        self.create_subscription(String, '/voice/reply', lambda m: self.replies.append(m.data), 10)
        self.create_subscription(String, '/nav/state', self._nav, QoSProfile(
            depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.create_subscription(PoseStamped, '/sim/ground_truth', self._gt, 10)
        self.results = []

    def _nav(self, m):
        self.nav = json.loads(m.data)

    def _gt(self, m):
        q = m.pose.orientation
        self.gt = (m.pose.position.x, m.pose.position.y, 2 * math.atan2(q.z, q.w))
        self.gt_hist.append((time.monotonic(), self.gt))

    def spin(self, sec, until=None):
        end = time.monotonic() + sec
        while time.monotonic() < end:
            rclpy.spin_once(self, timeout_sec=0.05)
            if until and until():
                return True
        return False

    def say(self, text, wait=3.0):
        self.replies.clear()
        self.pub_text.publish(String(data=text))
        self.spin(wait, until=lambda: bool(self.replies))
        self.spin(0.3)
        r = ' / '.join(self.replies)
        print(f'  🗣 {text}\n  🤖 {r}')
        return r

    def check(self, ok, what):
        self.results.append((ok, what))
        print(f'  {"✅" if ok else "❌"} {what}')
        return ok

    def drive_to(self, x, y, timeout=40.0):
        """ขับแบบคนถือจอย (P-control บนตำแหน่งจริง) ผ่าน twist_mux ช่อง key"""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            rclpy.spin_once(self, timeout_sec=0.05)
            if self.gt is None:
                continue
            gx, gy, th = self.gt
            ex, ey = x - gx, y - gy
            if math.hypot(ex, ey) < 0.05:
                break
            vx = ex * math.cos(th) + ey * math.sin(th)
            vy = -ex * math.sin(th) + ey * math.cos(th)
            s = min(1.0, 0.25 / max(1e-6, math.hypot(vx, vy)) * min(1.0, 2 * math.hypot(ex, ey)))
            t = Twist()
            t.linear.x, t.linear.y = vx * s, vy * s
            t.angular.z = -1.0 * th                     # หันหน้าไป +x เสมอ ให้ lidar เห็นเหมือนเดิม
            self.pub_key.publish(t)
        self.pub_key.publish(Twist())
        self.spin(0.8)
        return self.gt and math.hypot(x - self.gt[0], y - self.gt[1]) < 0.1


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--lang', choices=list(PHRASES), default='th')
    P = PHRASES[ap.parse_args().lang]
    T, B, M = P['table'], P['bed'], P['map']
    rclpy.init()
    n = E2E()
    # ตั้งภาษาเหมือนกดปุ่มบนหน้าเว็บ (web_server ก็ส่ง /voice/lang แบบ latched)
    from rclpy.qos import DurabilityPolicy as _D, QoSProfile as _Q
    lang_pub = n.create_publisher(String, '/voice/lang', _Q(depth=1, durability=_D.TRANSIENT_LOCAL))
    lang_pub.publish(String(data=ap.parse_args().lang))
    if not n.spin(8, until=lambda: n.nav and n.gt and n.pub_text.get_subscription_count() > 0):
        print('ไม่เจอ sim_nav.sh (ROS_DOMAIN_ID ต้องตรงกัน) หรือ intent_node ยังไม่ขึ้น')
        return 2
    n.spin(0.5)

    print('\n[1] สร้างแผนที่')
    if n.nav.get('mode') != 'mapping':
        n.say(P['start'])
    n.check(n.spin(90, until=lambda: n.nav.get('mode') == 'mapping' and n.nav.get('stack') == 'ready'),
            f'โหมดสร้างแผนที่พร้อม ({n.nav.get("stack")})')
    n.spin(2)

    print('\n[2] ขับไปข้างโต๊ะ แล้วบันทึกจุด')
    for p in ((2.2, 2.3), (3.1, 2.0)):
        n.drive_to(*p)
    table_gt = n.gt
    print(f'  ตำแหน่งจริงตอนบันทึก: ({table_gt[0]:.2f}, {table_gt[1]:.2f})')
    n.spin(1.5)                                       # ให้ SLAM อัปเดตตำแหน่งก่อน
    r = n.say(P['mark_table'])
    n.spin(1.5, until=lambda: T in (n.nav.get('waypoints') or {}))
    n.check(T in (n.nav.get('waypoints') or {}), f'มีจุด "{T}" ใน /nav/state ({r})')

    print('\n[3] บันทึกชื่อซ้ำต้องถามก่อน')
    r = n.say(P['mark_table'])
    n.check('อยู่แล้ว' in r, 'ถามก่อนทับ')
    r = n.say(P['no'])
    n.check('ไม่ทับ' in r, 'ตอบ "ไม่" แล้วไม่ทับ')

    print('\n[4] ขับเข้าห้องนอน')
    for p in ((2.1, 3.0), (2.1, 4.1), (3.0, 4.4)):
        n.drive_to(*p)
    n.spin(1.5)
    n.say(P['mark_bed'])
    n.spin(1.5)
    r = n.say(P['list'])
    n.check(T in r and B in r, 'บอกรายชื่อจุดครบ')

    print('\n[5] ไปหาโต๊ะ')
    start_d = math.hypot(n.gt[0] - table_gt[0], n.gt[1] - table_gt[1])
    t0 = time.monotonic()
    r = n.say(P['go_table'])
    n.check(f'กำลังไป{T}' in r, f'ตอบ "กำลังไป{T}"')
    n.replies.clear()
    n.spin(5, until=lambda: n.nav.get('goal_state') == 'active')
    ok = n.spin(120, until=lambda: n.nav.get('goal_state') in ('succeeded', 'aborted', 'canceled', 'failed'))
    n.spin(1.5)
    err = math.hypot(n.gt[0] - table_gt[0], n.gt[1] - table_gt[1])
    print(f'  ผล Nav2: {n.nav.get("goal_state")} · ใช้ {time.monotonic() - t0:.1f} s · เริ่มห่าง {start_d:.2f} m'
          f' · หุ่นพูด: {" / ".join(n.replies)}')
    n.check(ok and n.nav.get('goal_state') == 'succeeded', 'Nav2 ไปถึง (succeeded)')
    n.check(any(f'ถึง{T}' in x for x in n.replies), f'พูด "ถึง{T}แล้ว"')
    n.check(err <= TOL, f'ห่างจากจุดที่บันทึกจริง {err:.3f} m (เกณฑ์ ≤ {TOL} m)')

    print('\n[6] ไปห้องนอน แล้ว "หยุด" กลางทาง')
    n.say(P['go_bed'])
    n.spin(5, until=lambda: n.nav.get('goal_state') == 'active')
    n.spin(4)
    p0 = n.gt
    moved = math.hypot(p0[0] - table_gt[0], p0[1] - table_gt[1])
    t_stop = time.monotonic()
    n.say(P['stop'], wait=1.0)
    n.spin(2.0)
    win = [(t, p) for t, p in n.gt_hist if t > t_stop + 1.0]
    drift = max((math.hypot(p[0] - win[0][1][0], p[1] - win[0][1][1]) for t, p in win), default=99)
    n.check(moved > 0.15, f'ก่อนสั่งหยุด หุ่นออกเดินแล้ว {moved:.2f} m')
    n.check(drift < 0.02, f'หลัง "หยุด" 1 วินาที หุ่นนิ่ง (ขยับต่อ {drift:.3f} m)')
    n.check(n.nav.get('goal_state') != 'active', f'เป้าหมายถูกยกเลิก ({n.nav.get("goal_state")})')

    print('\n[7] บันทึกแผนที่')
    r = n.say(P['save'])
    if 'อยู่แล้ว' in r:
        r = n.say(P['yes'])
    n.spin(15, until=lambda: M in (n.nav.get('maps') or []))
    n.check(M in (n.nav.get('maps') or []), f'แผนที่ "{M}" อยู่ในรายการ')
    lang_pub.publish(String(data='th'))
    n.spin(0.5)

    bad = [w for ok, w in n.results if not ok]
    print(f'\nสรุป: ผ่าน {len(n.results) - len(bad)}/{len(n.results)}')
    for w in bad:
        print(f'  ❌ {w}')
    n.destroy_node()
    rclpy.shutdown()
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
