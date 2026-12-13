# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""ระยะจากหุ่นถึงวัตถุที่ YOLO เห็น (ไม่พึ่ง ROS -> เทสได้)

กล้อง RGB บอกแค่ "ทิศ" ของวัตถุ ระยะได้จาก 2 แหล่ง:
1. lidar  : จุด /scan ที่อยู่ในช่วงมุมของกรอบ (มองจากตำแหน่งกล้อง) -> แม่น (±2-3 ซม.)
            ใช้ได้เมื่อวัตถุตัดระนาบ lidar (คน, เก้าอี้, โต๊ะ, กำแพง)
2. size   : ขนาดจริงโดยประมาณของคลาส ÷ ความสูงกรอบ (pinhole) -> หยาบ (±20-30%)
            ใช้เมื่อวัตถุอยู่สูง/ต่ำกว่าระนาบ lidar เช่น ขวดน้ำบนโต๊ะ (lidar จะเห็นกำแพงข้างหลังแทน)

พิกัด base_link: x หน้า, y ซ้าย  ·  มุม + = ซ้าย
"""
import math

# ความสูงจริงโดยประมาณ (เมตร) ของคลาส COCO ที่เจอบ่อย
SIZE_PRIOR = {
    'person': 1.65, 'bottle': 0.23, 'cup': 0.10, 'wine glass': 0.18, 'chair': 0.85, 'couch': 0.85,
    'potted plant': 0.40, 'bed': 0.60, 'dining table': 0.75, 'toilet': 0.75, 'tv': 0.50, 'laptop': 0.24,
    'cell phone': 0.14, 'book': 0.23, 'clock': 0.30, 'vase': 0.25, 'teddy bear': 0.30, 'backpack': 0.45,
    'handbag': 0.30, 'suitcase': 0.60, 'umbrella': 0.90, 'dog': 0.50, 'cat': 0.28, 'bicycle': 1.00,
    'motorcycle': 1.10, 'car': 1.50, 'sports ball': 0.22, 'keyboard': 0.04, 'mouse': 0.04,
    'remote': 0.17, 'scissors': 0.18, 'bowl': 0.08, 'banana': 0.20, 'apple': 0.08, 'orange': 0.08,
    'refrigerator': 1.70, 'microwave': 0.30, 'oven': 0.80, 'sink': 0.25, 'bench': 0.80,
}


class RangeEstimator:
    def __init__(self, hfov_deg=60.0, vfov_deg=None, cam_x=0.15, cam_y=0.0,
                 shrink=0.6, min_points=2, percentile=0.25, max_range=10.0, lidar_vs_size=1.8):
        self.hfov = math.radians(hfov_deg)
        # 4:3 -> vfov ตาม hfov ถ้าไม่ได้กำหนด
        self.vfov = math.radians(vfov_deg) if vfov_deg else 2 * math.atan(math.tan(self.hfov / 2) * 0.75)
        self.cam_x, self.cam_y = cam_x, cam_y
        self.shrink, self.min_points, self.pct = shrink, min_points, percentile
        self.max_range, self.lidar_vs_size = max_range, lidar_vs_size
        self.pts = []          # [(bearing จากกล้อง, ระยะจากกล้อง)] เรียงตาม bearing
        self.scan_time = None

    # ---------------------------------------------------------------- lidar
    def set_scan(self, ranges, angle_min, angle_inc, lidar_pose=(0.0, 0.0, 0.0), stamp=None,
                 range_min=0.05, range_max=None):
        """ranges ของ LaserScan + ตำแหน่ง lidar บน base_link (x, y, yaw)"""
        lx, ly, lyaw = lidar_pose
        rmax = range_max or self.max_range
        pts = []
        for i, r in enumerate(ranges):
            if not (range_min < r < rmax) or math.isinf(r) or math.isnan(r):
                continue
            a = angle_min + i * angle_inc + lyaw
            px, py = lx + r * math.cos(a), ly + r * math.sin(a)
            dx, dy = px - self.cam_x, py - self.cam_y
            if dx <= 0.02:                      # อยู่หลังกล้อง
                continue
            pts.append((math.atan2(dy, dx), math.hypot(dx, dy)))
        pts.sort()
        self.pts, self.scan_time = pts, stamp

    def _bearing(self, u, w):
        fx = (w / 2) / math.tan(self.hfov / 2)
        return math.atan((w / 2 - u) / fx)

    def lidar_range(self, box, w):
        x1, _y1, x2, _y2 = box
        c, half = (x1 + x2) / 2, (x2 - x1) / 2 * self.shrink
        b_left, b_right = self._bearing(c - half, w), self._bearing(c + half, w)
        lo, hi = min(b_left, b_right), max(b_left, b_right)
        # กรอบแคบมาก -> ขยายให้ครอบอย่างน้อย ~1.5° (A1 ห่างกันจุดละ ~1°)
        if hi - lo < math.radians(1.5):
            mid = (hi + lo) / 2
            lo, hi = mid - math.radians(0.75), mid + math.radians(0.75)
        d = sorted(r for b, r in self.pts if lo <= b <= hi)
        if len(d) < self.min_points:
            return None
        return d[min(len(d) - 1, int(len(d) * self.pct))]

    # ---------------------------------------------------------------- size
    def size_range(self, box, h, name):
        real = SIZE_PRIOR.get(name)
        if not real:
            return None
        _x1, y1, _x2, y2 = box
        if y1 <= 2 or y2 >= h - 2:              # กรอบโดนขอบภาพ = เห็นไม่ครบตัว ใช้ไม่ได้
            return None
        fy = (h / 2) / math.tan(self.vfov / 2)
        px = max(y2 - y1, 1)
        return real * fy / px

    # ---------------------------------------------------------------- รวม
    def estimate(self, box, w, h, name):
        """คืน dict {dist (m), src: lidar|size, bearing (deg, + = ซ้าย)} หรือ None"""
        bearing = math.degrees(self._bearing((box[0] + box[2]) / 2, w))
        lid = self.lidar_range(box, w) if self.pts else None
        siz = self.size_range(box, h, name)
        if lid is not None and siz is not None and lid > siz * self.lidar_vs_size:
            lid = None                          # lidar ทะลุไปเห็นของข้างหลัง (วัตถุไม่อยู่ในระนาบ lidar)
        if lid is not None:
            return {'dist': round(lid, 2), 'src': 'lidar', 'bearing': round(bearing, 1)}
        if siz is not None and siz < self.max_range:
            return {'dist': round(siz, 1), 'src': 'size', 'bearing': round(bearing, 1)}
        return {'dist': None, 'src': None, 'bearing': round(bearing, 1)}
