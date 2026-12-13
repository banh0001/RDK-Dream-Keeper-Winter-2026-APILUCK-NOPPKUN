# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
import math

import pytest

from voice_control.intent_schema import IntentError, describe_intent, validate_intent
from voice_control.motion_plan import Limits, build_plan, twist_at

LIM = Limits(max_linear=0.3, max_angular=1.0, default_linear=0.2,
             default_angular=0.5, max_distance=3.0, max_angle=720.0, max_action_time=20.0)


def test_move_forward():
    plan = build_plan({'action': 'move', 'dir': 'forward', 'dist': 1.0}, LIM)
    (vx, vy, wz, t), = plan.segments
    assert (vx, vy, wz) == (0.2, 0.0, 0.0)
    assert t == pytest.approx(5.0)


def test_strafe_uses_linear_y():
    plan = build_plan({'action': 'strafe', 'dir': 'right', 'dist': 0.4}, LIM)
    vx, vy, wz, t = plan.segments[0]
    assert vx == 0.0 and vy == pytest.approx(-0.2) and wz == 0.0


def test_diagonal_speed_magnitude():
    plan = build_plan({'action': 'diagonal', 'dir': 'backward_left', 'dist': 1.0}, LIM)
    vx, vy, _, t = plan.segments[0]
    assert vx < 0 < vy
    assert math.hypot(vx, vy) == pytest.approx(0.2)
    assert t == pytest.approx(5.0)


def test_rotate_right_is_negative():
    plan = build_plan({'action': 'rotate', 'dir': 'right', 'angle': 90}, LIM)
    _, _, wz, t = plan.segments[0]
    assert wz == pytest.approx(-0.5)
    assert t == pytest.approx(math.pi / 2 / 0.5)


def test_speed_clamped():
    plan = build_plan({'action': 'move', 'dir': 'forward', 'dist': 1.0, 'speed': 2.0}, LIM)
    assert plan.segments[0][0] == pytest.approx(0.3)
    assert plan.notes


def test_angular_clamped():
    plan = build_plan({'action': 'rotate', 'dir': 'left', 'angle': 90, 'speed': 3.0}, LIM)
    assert plan.segments[0][2] == pytest.approx(1.0)


def test_distance_and_time_clamped():
    plan = build_plan({'action': 'move', 'dir': 'forward', 'dist': 10.0, 'speed': 0.1}, LIM)
    # 3 m / 0.1 = 30 s -> ตัดเหลือ 20 s
    assert plan.duration == pytest.approx(20.0)
    assert len(plan.notes) == 2


def test_dance_clamped_and_repeated():
    dances = {'shake': {'repeat': 2, 'steps': [
        {'wz': 5.0, 't': 0.5}, {'wz': -5.0, 't': 0.5}]}}
    plan = build_plan({'action': 'dance', 'name': 'shake'}, LIM, dances)
    assert len(plan.segments) == 4
    assert all(abs(s[2]) <= 1.0 for s in plan.segments)


def test_twist_at():
    plan = build_plan({'action': 'move', 'dir': 'forward', 'dist': 0.2}, LIM)
    assert twist_at(plan, 0.5) == (0.2, 0.0, 0.0)
    assert twist_at(plan, 1.5) is None


def test_stop_plan_empty():
    assert build_plan({'action': 'stop'}, LIM).segments == []


@pytest.mark.parametrize('bad', [
    '{not json',
    '[]',
    '{"action": "fly"}',
    '{"action": "move", "dir": "left", "dist": 1}',
    '{"action": "move", "dir": "forward", "dist": -1}',
    '{"action": "move", "dir": "forward", "dist": "abc"}',
    '{"action": "rotate", "dir": "left", "angle": 99999}',
    '{"action": "dance", "name": "moonwalk"}',
])
def test_validate_rejects(bad):
    with pytest.raises(IntentError):
        validate_intent(bad, dance_names={'dance', 'shake'})


def test_validate_fills_defaults():
    it = validate_intent('{"action": "strafe", "dir": "left", "dist": null, "speed": null}',
                         defaults={'dist': 0.5})
    assert it == {'action': 'strafe', 'dir': 'left', 'dist': 0.5}


def test_describe():
    assert describe_intent({'action': 'move', 'dir': 'forward', 'dist': 1.0}) == 'เดินหน้า 1 เมตรครับ'
    assert 'หมุนขวา 90' in describe_intent({'action': 'rotate', 'dir': 'right', 'angle': 90.0})
