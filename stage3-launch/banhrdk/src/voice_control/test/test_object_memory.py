# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""object_memory: ทิศจากกรอบ, ระยะจากไลดาร์/ขนาด, การรวมการเห็นซ้ำ, จุดยืนรอบวัตถุ"""
import math

from voice_control.object_memory import (ObjectStore, approach_poses, bearing_of, best_match, choose_range,
                                         lidar_range, size_range)


def test_bearing_center_left_right():
    assert bearing_of([300, 0, 340, 10], 640, 60) == 0.0
    assert bearing_of([0, 0, 40, 10], 640, 60) > math.radians(25)      # ซ้ายของภาพ = + (ซ้าย)
    assert bearing_of([600, 0, 640, 10], 640, 60) < -math.radians(25)


def test_lidar_range_picks_points_in_direction():
    pts = [(2.0, 0.0), (2.05, 0.02), (1.0, 1.0), (0.05, 0.0)]
    assert abs(lidar_range(pts, 0.0) - 2.0) < 0.06
    assert abs(lidar_range(pts, math.pi / 4) - math.sqrt(2)) < 1e-6
    assert lidar_range(pts, math.pi) is None


def test_size_range_and_cut_boxes():
    r = size_range([100, 100, 140, 200], 480, 46, 'bottle')       # ขวด 0.25 m สูง 100 px
    assert 1.2 < r < 1.5
    assert size_range([100, 0, 140, 200], 480, 46, 'bottle') is None   # ชนขอบบน
    assert size_range([100, 100, 140, 200], 480, 46, 'unknown thing') is None


def test_choose_range_rules():
    assert choose_range(1.0, 1.1, 4)[1] == 'lidar'
    assert choose_range(3.0, 1.0, 4)[1] == 'size'        # ไลดาร์ทะลุไปโดนผนัง
    assert choose_range(0.3, 1.5, 4) is None             # มีอะไรบัง
    assert choose_range(None, None, 4) is None
    assert choose_range(5.0, None, 4) is None            # ไกลเกิน


def test_store_merges_and_confirms():
    s = ObjectStore(merge_dist=0.6, min_hits=2)
    a = s.add('bottle', 'ขวด', 1.0, 1.0, 0.8, 1.0, now=0)
    assert s.confirmed() == []
    b = s.add('bottle', 'ขวด', 1.2, 1.0, 0.8, 1.0, now=1)
    assert a is b and len(s.confirmed()) == 1 and abs(b['x'] - 1.1) < 1e-6
    s.add('bottle', 'ขวด', 3.0, 1.0, 0.8, 1.0, now=2)     # ไกลกัน = อีกขวด
    s.add('cup', 'แก้ว', 1.0, 1.0, 0.8, 1.0, now=2)       # คนละชนิด
    assert len(s.objects) == 3
    s.prune(max_age=10, now=100)                           # เห็นครั้งเดียวนานแล้ว -> ลืม
    assert [o['cls'] for o in s.objects] == ['bottle']


def test_best_match_prefers_seen_often_and_near():
    objs = [{'id': 1, 'cls': 'bottle', 'x': 5, 'y': 0, 'hits': 2, 'last': 100},
            {'id': 2, 'cls': 'bottle', 'x': 1, 'y': 0, 'hits': 2, 'last': 100},
            {'id': 3, 'cls': 'cup', 'x': 0, 'y': 0, 'hits': 9, 'last': 100}]
    assert best_match(objs, 'bottle', (0, 0))['id'] == 2
    assert best_match(objs, 'chair', (0, 0)) is None


def test_approach_poses_face_object_and_start_near_robot():
    poses = approach_poses((2.0, 0.0), (0.0, 0.0), dist=0.7)
    x, y, yaw = poses[0]
    assert abs(x - 1.3) < 1e-6 and abs(y) < 1e-6 and abs(yaw) < 1e-6      # ด้านที่หันหาหุ่น หันหน้าเข้าวัตถุ
    for x, y, yaw in poses:
        assert abs(math.hypot(x - 2, y) - 0.7) < 1e-6
        assert abs(math.atan2(math.sin(math.atan2(-y, 2 - x) - yaw), math.cos(math.atan2(-y, 2 - x) - yaw))) < 1e-6
