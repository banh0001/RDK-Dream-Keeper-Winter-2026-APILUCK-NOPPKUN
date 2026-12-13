# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
import math

import pytest

from voice_control.follow_control import (
    FollowParams, bearing_from_box, chase_cmd, dist_from_person_box, front_clearance, pick_target, range_at)

P = FollowParams()


def scan_with(obstacles, n=720, rmax=12.0):
    """scan 360° ที่มีวัตถุตามมุม (deg) -> ระยะ (m) ที่เหลือเป็นผนังไกล 5 m"""
    ranges = []
    for i in range(n):
        a = -math.pi + i * 2 * math.pi / n
        r = 5.0
        for deg, (dist, width) in obstacles.items():
            if abs(math.degrees(math.atan2(math.sin(a - math.radians(deg)), math.cos(a - math.radians(deg))))) <= width:
                r = min(r, dist)
        ranges.append(r)
    return {'angle_min': -math.pi, 'angle_increment': 2 * math.pi / n, 'range_min': 0.05, 'range_max': rmax, 'ranges': ranges}


def test_bearing_center_left_right():
    assert bearing_from_box([300, 0, 340, 100], 640, 60) == pytest.approx(0.0)
    assert bearing_from_box([0, 0, 2, 100], 640, 60) == pytest.approx(math.radians(30), abs=0.01)   # ขอบซ้าย = +ครึ่ง FOV
    assert bearing_from_box([638, 0, 640, 100], 640, 60) < 0                                       # ขวา = ลบ


def test_person_distance_from_box():
    # คนสูง 1.65 m ที่ 2 m ใน vfov 46°, ภาพสูง 480 -> สูงประมาณ 1.65*f/2
    f = 240 / math.tan(math.radians(23))
    h = 1.65 * f / 2.0
    d = dist_from_person_box([300, 240 - h / 2, 340, 240 + h / 2], 480, 46, 1.65)
    assert d == pytest.approx(2.0, rel=0.01)
    assert dist_from_person_box([300, 0, 340, 480], 480, 46, 1.65) is None   # ถูกตัดขอบ


def test_range_at_bearing():
    s = scan_with({20: (1.2, 5)})
    assert range_at(s, math.radians(20)) == pytest.approx(1.2)
    assert range_at(s, math.radians(-60)) == pytest.approx(5.0)


def test_chase_turns_first_then_drives():
    vx, wz = chase_cmd(math.radians(50), 3.0, P, 1.0)
    assert vx == 0 and wz == pytest.approx(P.max_angular)          # หันก่อน
    vx, wz = chase_cmd(0.0, 3.0, P, 1.0)
    assert vx == pytest.approx(P.max_linear) and wz == 0           # ตรงแล้ว -> เดิน (จำกัดความเร็ว)
    vx, _ = chase_cmd(0.0, 1.0, P, 1.0)
    assert vx == 0                                                  # ถึงระยะแล้ว -> หยุด
    vx, _ = chase_cmd(0.0, 0.5, P, 1.0)
    assert -0.08 <= vx < 0                                          # ใกล้เกิน -> ถอยช้าๆ


def test_chase_blocked_by_obstacle():
    vx, _ = chase_cmd(0.0, 3.0, P, 1.0, front=0.3)
    assert vx == 0
    s = scan_with({0: (0.25, 10)})
    assert front_clearance(s) == pytest.approx(0.25)


def test_unknown_distance_only_turns():
    vx, wz = chase_cmd(math.radians(10), None, P, 1.0)
    assert vx == 0 and wz > 0


def test_pick_target_tracks_same_box():
    dets = [{'name': 'person', 'conf': 0.9, 'box': [0, 0, 100, 300]},
            {'name': 'person', 'conf': 0.8, 'box': [400, 0, 460, 200]},
            {'name': 'chair', 'conf': 0.9, 'box': [200, 200, 300, 300]}]
    assert pick_target(dets, 'person')['box'] == [0, 0, 100, 300]                 # ใหญ่สุด
    assert pick_target(dets, 'person', prev_box=[405, 5, 465, 205])['box'] == [400, 0, 460, 200]   # คนเดิม
    assert pick_target(dets, 'bottle') is None
    assert pick_target([{'name': 'person', 'conf': 0.3, 'box': [0, 0, 1, 1]}], 'person') is None
