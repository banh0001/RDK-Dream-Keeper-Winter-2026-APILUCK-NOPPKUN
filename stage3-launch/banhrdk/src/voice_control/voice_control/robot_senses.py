# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""สิ่งที่หุ่น "รับรู้" ให้ chat agent ใช้ตอบ (ฟังก์ชันล้วน ไม่พึ่ง ROS -> เทสได้)

- describe_view(det)            : ผล YOLO ล่าสุด -> สรุปว่าเห็นอะไร อยู่ซ้าย/ขวา/ตรงหน้า ใกล้/ไกล
- where_is(objects, target, ..) : วัตถุที่ object_memory จำตำแหน่งไว้ -> อยู่ทางไหน ห่างเท่าไร เห็นล่าสุดเมื่อไร
- PersonGreeter                 : ตัดสินใจว่าควรทักคนที่เดินเข้ามาหรือยัง (กันทักซ้ำ/ทักตอนกำลังคุย)
"""
import math
import random
import time
from collections import deque

from .coco_th import thai_name


def _side(cx, w):
    r = cx / max(w, 1)
    return 'ทางซ้าย' if r < 0.35 else 'ทางขวา' if r > 0.65 else 'ตรงหน้า'


def _closeness(box_h, h):
    r = box_h / max(h, 1)
    return 'ใกล้มาก' if r > 0.6 else 'ใกล้' if r > 0.3 else 'ไกลหน่อย'


def _distance(d):
    """ระยะจริงจาก RDK X5 (lidar แม่น / size ประมาณ) -> ข้อความ ถ้าไม่มีคืน None"""
    dist = d.get('dist')
    if dist is None:
        return None
    if d.get('dist_src') == 'lidar':
        return f'ห่าง {dist:.1f} เมตร' if dist >= 1 else f'ห่าง {round(dist * 100)} เซนติเมตร'
    return f'ห่างประมาณ {dist:.1f} เมตร'


def describe_view(det, min_conf=0.4, max_items=6):
    """det = JSON ของ /yolo/detections -> dict สั้นๆ สำหรับส่งให้ AI"""
    if not det:
        return {'กล้อง': 'ไม่มีภาพจากกล้อง/YOLO (กล้องหรือ YOLO อาจไม่ได้เปิด)'}
    w, h = det.get('w') or 640, det.get('h') or 480
    items = [d for d in det.get('dets', []) if d.get('conf', 0) >= min_conf]
    if not items:
        return {'เห็น': 'ไม่เห็นวัตถุที่รู้จัก'}
    groups = {}
    for d in items:
        x1, y1, x2, y2 = d['box']
        th = d.get('th') or thai_name(d['name'])
        groups.setdefault(th, []).append(
            (_side((x1 + x2) / 2, w), _distance(d) or _closeness(y2 - y1, h), round(d.get('conf', 0), 2),
             -d['dist'] if d.get('dist') is not None else (y2 - y1) * (x2 - x1)))   # ใกล้ก่อน
    out = []
    for th, g in sorted(groups.items(), key=lambda kv: -max(a[3] for a in kv[1])):   # ชิ้นใหญ่/ใกล้ก่อน
        g.sort(key=lambda a: -a[3])
        out.append(f'{th} {len(g)} ' + ('ชิ้น' if th != 'คน' else 'คน') + ': ' +
                   ', '.join(f'{s} {c}' for s, c, _conf, _a in g[:3]))
    return {'เห็น': out[:max_items]}


def _ago(sec):
    sec = max(0, int(sec))
    if sec < 90:
        return 'เมื่อกี้'
    if sec < 3600:
        return f'ประมาณ {round(sec / 60)} นาทีก่อน'
    if sec < 86400:
        return f'ประมาณ {round(sec / 3600)} ชั่วโมงก่อน'
    return f'ประมาณ {round(sec / 86400)} วันก่อน'


def _direction(dx, dy, yaw):
    """มุมของวัตถุเทียบกับด้านหน้าหุ่น -> คำบอกทิศ"""
    ang = math.degrees(math.atan2(dy, dx) - yaw)
    ang = (ang + 180) % 360 - 180            # -180..180, + = ซ้าย
    if abs(ang) < 25:
        return 'ข้างหน้า'
    if abs(ang) > 150:
        return 'ข้างหลัง'
    side = 'ซ้าย' if ang > 0 else 'ขวา'
    return f'ด้าน{side}' if abs(ang) > 60 else f'เฉียง{side}ไปข้างหน้า' if abs(ang) <= 90 else f'เฉียง{side}ไปข้างหลัง'


def where_is(objects, target, robot=None, now=None):
    """objects = /objects/state['objects'], target = ชื่อคลาส COCO (อังกฤษ) หรือชื่อไทย"""
    now = now or time.time()
    t = (target or '').strip().lower()
    found = [o for o in objects or [] if o.get('cls', '').lower() == t or o.get('th') == target]
    if not found:
        known = sorted({o.get('th') or o.get('cls') for o in objects or []})
        return {'ผล': f'ไม่เคยเห็น{thai_name(t) if t else target}บนแผนที่นี้',
                'ของที่จำได้': known or 'ยังไม่ได้จำอะไรเลย (ต้องเปิดโหมดแผนที่/นำทางก่อน หุ่นถึงจะจำตำแหน่งของได้)'}
    out = []
    for o in sorted(found, key=lambda o: -o.get('last', 0))[:3]:
        item = {'ชื่อ': o.get('th') or o.get('cls'), 'เห็นล่าสุด': _ago(now - o.get('last', now)),
                'เห็นกี่ครั้ง': o.get('hits')}
        if robot and len(robot) >= 2:
            dx, dy = o['x'] - robot[0], o['y'] - robot[1]
            item['ห่างจากหุ่น'] = f'{math.hypot(dx, dy):.1f} เมตร'
            if len(robot) >= 3:
                item['ทิศ'] = _direction(dx, dy, robot[2])
        else:
            item['ตำแหน่งบนแผนที่'] = f'x={o["x"]}, y={o["y"]}'
        out.append(item)
    return {'ผล': out, 'ไปหาได้': 'ใช้ track_object mode find เพื่อให้หุ่นเดินไปตรงนั้น'}


GREETINGS = {
    'morning': ['สวัสดีตอนเช้าครับ', 'อรุณสวัสดิ์ครับ วันนี้มีอะไรให้ลูลู่ช่วยไหมครับ'],
    'day': ['สวัสดีครับ', 'หวัดดีครับ มีอะไรให้ช่วยไหมครับ', 'สวัสดีครับ ยินดีที่ได้เจอครับ'],
    'evening': ['สวัสดีตอนเย็นครับ', 'สวัสดีครับ เหนื่อยไหมครับวันนี้'],
}


def greeting_text(name='ลูลู่', hour=None, rng=random):
    hour = time.localtime().tm_hour if hour is None else hour
    key = 'morning' if 5 <= hour < 11 else 'evening' if 16 <= hour < 22 else 'day'
    return rng.choice(GREETINGS[key]).replace('ลูลู่', name)


class PersonGreeter:
    """ทักคนที่ "เดินเข้ามาใกล้" ครั้งเดียว: ต้องเห็นคนขนาดใหญ่พอติดกันหลายเฟรม
    และหายไปจากภาพนานพอก่อนจะทักใหม่ (กันทักซ้ำคนเดิมที่ยืนอยู่หน้าหุ่น)"""

    def __init__(self, min_height=0.45, frames=4, window=6, cooldown=90.0, absent_reset=20.0,
                 quiet_after_talk=20.0):
        self.min_height, self.frames, self.cooldown = min_height, frames, cooldown
        self.absent_reset, self.quiet_after_talk = absent_reset, quiet_after_talk
        self.hist = deque(maxlen=window)
        self.last_greet = -1e9
        self.last_seen = -1e9
        self.armed = True            # ต้องไม่เห็นคนสักพักก่อน ถึงจะทักรอบใหม่
        self.last_talk = -1e9

    def note_talk(self, now=None):
        self.last_talk = time.monotonic() if now is None else now

    def update(self, det, busy=False, now=None):
        """คืน True ถ้าควรทักตอนนี้"""
        now = time.monotonic() if now is None else now
        h = (det or {}).get('h') or 480
        near = any(d.get('name') == 'person' and d.get('conf', 0) >= 0.5 and
                   (d['box'][3] - d['box'][1]) / h >= self.min_height for d in (det or {}).get('dets', []))
        self.hist.append(near)
        if near:
            self.last_seen = now
        elif now - self.last_seen > self.absent_reset:
            self.armed = True
        if (self.armed and not busy and sum(self.hist) >= self.frames
                and now - self.last_greet > self.cooldown and now - self.last_talk > self.quiet_after_talk):
            self.last_greet, self.armed = now, False
            return True
        return False
