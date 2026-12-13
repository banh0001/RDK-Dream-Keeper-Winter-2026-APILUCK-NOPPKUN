# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""คำนวณตำแหน่งวัตถุจากกล้อง (ทิศ) + ไลดาร์ (ระยะ) และรวมการเห็นซ้ำเป็นวัตถุเดียว (ไม่ขึ้นกับ ROS)

ข้อจำกัดที่ต้องรู้:
- ไลดาร์วัดในระนาบเดียว (สูง ~17 cm): ของที่อยู่บนโต๊ะ ไลดาร์จะเห็นขาโต๊ะ/ผนังด้านหลังแทน
  -> เทียบกับระยะที่ประมาณจากความสูงกรอบ (ขนาดปกติของวัตถุชนิดนั้น) ถ้าต่างกันมากใช้ค่าจากกรอบ
- ตำแหน่งที่ได้คลาดได้ ~0.2–0.5 m จึงใช้ไปให้ "ใกล้" แล้วให้กล้องเข้าหาต่อ (behavior find)
"""
import math
import time

# ความสูงโดยประมาณ (m) ของวัตถุ COCO ที่เจอบ่อยในห้อง: ใช้ประมาณระยะจากความสูงกรอบ
TYPICAL_HEIGHT = {
    'person': 1.65, 'chair': 0.9, 'couch': 0.85, 'bed': 0.6, 'dining table': 0.75, 'tv': 0.5,
    'laptop': 0.25, 'bottle': 0.25, 'cup': 0.11, 'wine glass': 0.2, 'bowl': 0.08, 'book': 0.22,
    'backpack': 0.45, 'handbag': 0.3, 'suitcase': 0.6, 'cell phone': 0.15, 'keyboard': 0.05,
    'mouse': 0.04, 'potted plant': 0.45, 'teddy bear': 0.3, 'clock': 0.3, 'vase': 0.25,
    'umbrella': 0.9, 'sports ball': 0.22, 'dog': 0.55, 'cat': 0.3, 'refrigerator': 1.7,
    'microwave': 0.3, 'oven': 0.6, 'sink': 0.3, 'toilet': 0.75, 'remote': 0.04, 'scissors': 0.18,
}


def focal_px(size_px, fov_deg):
    return (size_px / 2.0) / math.tan(math.radians(fov_deg) / 2.0)


def bearing_of(box, img_w, hfov_deg, yaw_offset=0.0):
    """มุมของกึ่งกลางกรอบเทียบแกนหน้าหุ่น (rad, + = ซ้าย)"""
    cx = (box[0] + box[2]) / 2.0
    return math.atan2(img_w / 2.0 - cx, focal_px(img_w, hfov_deg)) + yaw_offset


def size_range(box, img_h, vfov_deg, cls):
    """ระยะจากความสูงกรอบ (ถ้ารู้ขนาดปกติและกรอบไม่ถูกตัดขอบภาพ) หรือ None"""
    hh = TYPICAL_HEIGHT.get(cls)
    h = box[3] - box[1]
    if hh is None or h < 8 or box[1] < 3 or box[3] > img_h - 3:
        return None
    return hh * focal_px(img_h, vfov_deg) / h


def lidar_range(points, bearing, half_width=math.radians(3.0), min_r=0.15):
    """points = [(x, y), ...] ในเฟรมหุ่น -> ระยะที่ 20 เปอร์เซ็นไทล์ในทิศ bearing ±half_width หรือ None"""
    vals = []
    for x, y in points:
        r = math.hypot(x, y)
        if r < min_r:
            continue
        d = math.atan2(math.sin(math.atan2(y, x) - bearing), math.cos(math.atan2(y, x) - bearing))
        if abs(d) <= half_width:
            vals.append(r)
    if not vals:
        return None
    vals.sort()
    return vals[int(0.2 * (len(vals) - 1))]


# ไลดาร์วัดถึงผิวด้านหน้า ไม่ใช่จุดกลางของวัตถุ -> บวกเพิ่มประมาณครึ่งความลึกของของทั่วไป
LIDAR_SURFACE_OFFSET = 0.15


def choose_range(lidar_r, size_r, max_range):
    """คืน (ระยะถึงกลางวัตถุ, ที่มา, น้ำหนัก) หรือ None"""
    if lidar_r is not None:
        lidar_r += LIDAR_SURFACE_OFFSET
    if lidar_r is not None and size_r is not None:
        ratio = lidar_r / size_r
        if 0.6 <= ratio <= 1.7:
            r, src, w = lidar_r, 'lidar', 1.0
        elif ratio > 1.7:             # ไลดาร์ทะลุไปโดนของด้านหลัง (วัตถุอยู่สูงกว่าระนาบไลดาร์)
            r, src, w = size_r, 'size', 0.5
        else:                         # มีของอื่นบังอยู่ข้างหน้า -> ไม่แน่ใจ
            return None
    elif lidar_r is not None:
        r, src, w = lidar_r, 'lidar', 0.7
    elif size_r is not None:
        r, src, w = size_r, 'size', 0.4
    else:
        return None
    if not 0.2 <= r <= max_range:
        return None
    return r, src, w


class ObjectStore:
    """วัตถุที่จำได้: {id, cls, th, x, y, hits, weight, conf, first, last}"""

    def __init__(self, merge_dist=0.6, min_hits=2):
        self.merge_dist, self.min_hits = merge_dist, min_hits
        self.objects = []
        self._next = 1

    def load(self, items):
        self.objects = [dict(o) for o in items or []]
        self._next = max([o.get('id', 0) for o in self.objects] + [0]) + 1

    def add(self, cls, th, x, y, conf, weight, now=None):
        now = time.time() if now is None else now
        best, best_d = None, self.merge_dist
        for o in self.objects:
            if o['cls'] != cls:
                continue
            d = math.hypot(o['x'] - x, o['y'] - y)
            if d < best_d:
                best, best_d = o, d
        w = max(1e-3, weight * conf)
        if best is None:
            best = {'id': self._next, 'cls': cls, 'th': th, 'x': x, 'y': y, 'hits': 0, 'weight': 0.0,
                    'conf': 0.0, 'first': now, 'last': now}
            self._next += 1
            self.objects.append(best)
        # ค่าเฉลี่ยถ่วงน้ำหนัก (น้ำหนักรวมสูงสุด 20 ให้ย้ายตามได้ถ้าของถูกขยับ)
        tot = min(best['weight'], 20.0) + w
        best['x'] = (best['x'] * min(best['weight'], 20.0) + x * w) / tot
        best['y'] = (best['y'] * min(best['weight'], 20.0) + y * w) / tot
        best['weight'] = tot
        best['hits'] += 1
        best['conf'] = max(best['conf'], conf)
        best['last'] = now
        return best

    def confirmed(self):
        return [o for o in self.objects if o['hits'] >= self.min_hits]

    def remove(self, obj_id=None, cls=None):
        before = len(self.objects)
        self.objects = [o for o in self.objects
                        if not ((obj_id is not None and o['id'] == obj_id) or (cls is not None and o['cls'] == cls))]
        return before - len(self.objects)

    def prune(self, max_age, now=None):
        """ลืมของที่เห็นแค่ครั้งเดียวนานแล้ว (น่าจะตรวจผิด)"""
        now = time.time() if now is None else now
        self.objects = [o for o in self.objects if o['hits'] >= self.min_hits or now - o['last'] < max_age]


def best_match(objects, cls, robot_xy=None):
    """วัตถุชนิด cls ที่น่าไปที่สุด: เห็นบ่อย/ล่าสุด และใกล้หุ่น"""
    cands = [o for o in objects if o['cls'] == cls]
    if not cands:
        return None
    now = max(o['last'] for o in cands)

    def score(o):
        s = math.log1p(o['hits']) - (now - o['last']) / 3600.0
        if robot_xy:
            s -= 0.15 * math.hypot(o['x'] - robot_xy[0], o['y'] - robot_xy[1])
        return s
    return max(cands, key=score)


def approach_poses(obj_xy, robot_xy, dist=0.7, n=12):
    """จุดยืนรอบวัตถุที่ระยะ dist (เรียงจากด้านที่หันหาหุ่นก่อน) พร้อม yaw หันหน้าเข้าหาวัตถุ"""
    ox, oy = obj_xy
    base = math.atan2(robot_xy[1] - oy, robot_xy[0] - ox) if robot_xy else 0.0
    out = []
    for k in range(n):
        step = (k + 1) // 2 * (1 if k % 2 else -1)
        a = base + step * 2 * math.pi / n
        x, y = ox + dist * math.cos(a), oy + dist * math.sin(a)
        out.append((x, y, math.atan2(oy - y, ox - x)))
    return out
