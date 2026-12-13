# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""คำนวณสำหรับเดินตาม/ตามหาวัตถุ (ฟังก์ชันล้วน ไม่ใช้ ROS -> ทดสอบได้)

พิกัดหุ่นตาม REP-103: มุม + = ทางซ้าย, wz + = หมุนซ้าย
"""
import math
from dataclasses import dataclass


@dataclass
class FollowParams:
    hfov_deg: float = 60.0          # มุมมองแนวนอนของกล้อง (Astra Pro RGB ~58-60°)
    vfov_deg: float = 46.0          # มุมมองแนวตั้ง (สำหรับประมาณระยะจากความสูงกรอบ)
    person_height: float = 1.65     # m ความสูงคนโดยประมาณ (ใช้เมื่อไลดาร์ไม่มีข้อมูล)
    follow_dist: float = 1.0        # m ระยะที่รักษาไว้เมื่อเดินตามคน
    approach_dist: float = 0.8      # m ระยะหยุดเมื่อตามหา "คน"
    object_stop_frac: float = 0.45  # วัตถุอื่น: หยุดเมื่อกรอบสูงเกินสัดส่วนนี้ของภาพ (= อยู่ใกล้แล้ว)
    max_linear: float = 0.25        # m/s
    object_linear: float = 0.12     # m/s ความเร็วสูงสุดตอนเข้าหาวัตถุที่ไม่ใช่คน (ไม่มีระยะจริง)
    max_angular: float = 0.7        # rad/s
    k_ang: float = 1.4
    k_lin: float = 0.6
    turn_first_deg: float = 30.0    # หันให้ตรงก่อน: |มุม| เกินนี้จะไม่เดินหน้า
    safety_front: float = 0.35      # m ไลดาร์เจอของข้างหน้าใกล้กว่านี้ -> ห้ามเดินหน้า
    safety_cone_deg: float = 30.0   # ครึ่งมุมของโซนข้างหน้าที่ตรวจ
    object_stop_dist: float = 0.40  # m วัตถุอื่น: หยุดเมื่อระยะ (จากกล้อง, ไลดาร์ของ RDK) เหลือเท่านี้


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def focal_px(size_px, fov_deg):
    return (size_px / 2.0) / math.tan(math.radians(fov_deg) / 2.0)


def bearing_from_box(box, img_w, hfov_deg, yaw_offset=0.0):
    """มุมของกึ่งกลางกรอบเทียบแกนหน้าหุ่น (rad, + = ซ้าย)"""
    cx = (box[0] + box[2]) / 2.0
    return math.atan2(img_w / 2.0 - cx, focal_px(img_w, hfov_deg)) + yaw_offset


def dist_from_person_box(box, img_h, vfov_deg, person_height):
    """ประมาณระยะคนจากความสูงกรอบ (ใช้ได้เมื่อเห็นทั้งตัว) หรือ None"""
    h = box[3] - box[1]
    if h < 10 or box[1] < 3 or box[3] > img_h - 3:     # ถูกตัดขอบภาพ -> เชื่อไม่ได้
        return None
    return person_height * focal_px(img_h, vfov_deg) / h


def angle_diff(a, b):
    return math.atan2(math.sin(a - b), math.cos(a - b))


def range_at(scan, bearing, half_width_deg=4.0, lidar_yaw=0.0):
    """ระยะไลดาร์ในทิศ bearing (เฟรมหุ่น) ใช้ค่าต่ำที่ 20 เปอร์เซ็นไทล์ของหน้าต่าง ±half_width กันจุดรบกวน"""
    if not scan:
        return None
    vals = []
    hw = math.radians(half_width_deg)
    for i, r in enumerate(scan['ranges']):
        if r is None or not math.isfinite(r) or r < scan['range_min'] or r > scan['range_max']:
            continue
        a = scan['angle_min'] + i * scan['angle_increment'] + lidar_yaw
        if abs(angle_diff(a, bearing)) <= hw:
            vals.append(r)
    if not vals:
        return None
    vals.sort()
    return vals[int(0.2 * (len(vals) - 1))]


def front_clearance(scan, cone_deg=30.0, lidar_yaw=0.0):
    """ระยะสิ่งกีดขวางใกล้สุดในโซนข้างหน้า ±cone_deg (None = ไม่มีข้อมูล)"""
    return range_at(scan, 0.0, cone_deg, lidar_yaw) if scan else None


def chase_cmd(bearing, dist, p: FollowParams, keep_dist, front=None, max_lin=None):
    """คำสั่ง (vx, wz) ให้หันเข้าหาเป้าและรักษาระยะ keep_dist

    dist None = ไม่รู้ระยะ -> หันอย่างเดียว
    """
    wz = clamp(p.k_ang * bearing, -p.max_angular, p.max_angular)
    if abs(bearing) < math.radians(2.0):
        wz = 0.0
    vx = 0.0
    if dist is not None and abs(bearing) < math.radians(p.turn_first_deg):
        err = dist - keep_dist
        if abs(err) > 0.05:
            vx = p.k_lin * err
        top = p.max_linear if max_lin is None else max_lin
        vx = clamp(vx, -0.08, top)                      # ถอยได้นิดหน่อยถ้าคนเข้ามาใกล้เกิน
        # ยิ่งต้องหันมาก ยิ่งเดินช้า
        vx *= max(0.0, math.cos(bearing * 2.0))
    if vx > 0 and front is not None and front < p.safety_front:
        vx = 0.0                                         # ข้างหน้ามีของ -> ห้ามเดินหน้า
    return vx, wz


def iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def pick_target(dets, target, prev_box=None, min_conf=0.45):
    """เลือกเป้าหมายจากผล YOLO: ต่อเนื่องจากกรอบเดิม (IoU) ถ้าไม่มี เลือกกรอบใหญ่สุด (ใกล้สุด)"""
    cands = [d for d in dets if d['name'] == target and d['conf'] >= min_conf]
    if not cands:
        return None
    if prev_box is not None:
        best = max(cands, key=lambda d: iou(d['box'], prev_box))
        if iou(best['box'], prev_box) > 0.1:
            return best
    return max(cands, key=lambda d: (d['box'][2] - d['box'][0]) * (d['box'][3] - d['box'][1]))


def open_headings(scan, lidar_yaw=0.0, step_deg=15.0, cone_deg=15.0, max_back_deg=180.0):
    """ทิศที่โล่ง (rad, เฟรมหุ่น) เรียงจากโล่งมากไปน้อย: [(heading, clearance)]

    ใช้ตอนตามหาแล้วหมุนครบรอบไม่เจอ -> เลือกทางที่โล่งที่สุดเพื่อเดินไปดูมุมอื่น
    max_back_deg = ไม่เลือกทิศที่เบนจากด้านหน้าเกินนี้ (กันเดินย้อนกลับทางเดิม)
    """
    if not scan:
        return []
    out = []
    n = int(round(360.0 / step_deg))
    for k in range(n):
        h = math.radians(-180.0 + k * step_deg)
        if abs(math.degrees(h)) > max_back_deg:
            continue
        r = range_at(scan, h, cone_deg, lidar_yaw)
        if r is not None:
            out.append((h, r))
    out.sort(key=lambda hr: (-round(hr[1], 1), abs(hr[0])))   # โล่งกว่าก่อน; เท่ากันเลือกทางที่ต้องหันน้อย
    return out


# ของชิ้นใหญ่/เฟอร์นิเจอร์ที่มักติดอยู่ในภาพ ไม่ใช่ "อันนี้" ที่คนยกให้ดู
BACKGROUND_CLASSES = {'dining table', 'bed', 'couch', 'tv', 'refrigerator', 'oven', 'sink', 'toilet',
                      'bench', 'chair', 'potted plant', 'microwave'}


def pick_shown_object(det, min_conf=0.45):
    """ "ตามหาอันนี้": เลือกวัตถุที่เด่นที่สุดในภาพตอนนี้ (ใหญ่ + อยู่กลางภาพ, ไม่ใช่คน/เฟอร์นิเจอร์ถ้ามีตัวเลือกอื่น)

    det = JSON ของ /yolo/detections -> dict ของวัตถุที่เลือก หรือ None
    """
    if not det:
        return None
    w = det.get('w') or 640
    cands = [d for d in det.get('dets', []) if d.get('conf', 0) >= min_conf and d.get('name') != 'person']
    if not cands:
        return None

    # มีของชิ้นเล็กที่ไม่ใช่เฟอร์นิเจอร์ -> เลือกจากกลุ่มนั้นก่อน (โต๊ะ/เก้าอี้ที่ติดภาพมักใหญ่กว่าของที่ยกให้ดู)
    small = [d for d in cands if d['name'] not in BACKGROUND_CLASSES]
    cands = small or cands

    def score(d):
        x1, y1, x2, y2 = d['box']
        area = max(0.0, x2 - x1) * max(0.0, y2 - y1)
        center = 1.0 - min(1.0, abs((x1 + x2) / 2 - w / 2) / (w / 2))     # 1 = กลางภาพ
        return area * (0.4 + 0.6 * center) * d['conf']

    return max(cands, key=score)
