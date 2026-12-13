# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""แปลง intent เป็นลำดับ segment ของความเร็ว (open-loop ตามเวลา) พร้อม clamp ความปลอดภัย

Segment = (vx, vy, wz, duration_s)   หน่วย m/s, m/s, rad/s, s
ทิศตาม REP-103: +x หน้า, +y ซ้าย, +wz ทวนเข็ม (หมุนซ้าย)
"""
import math
from dataclasses import dataclass, field


@dataclass
class Limits:
    max_linear: float = 0.3        # m/s (ขนาดของเวกเตอร์ vx,vy)
    max_angular: float = 1.0       # rad/s
    default_linear: float = 0.2    # m/s เมื่อไม่ระบุ speed
    default_angular: float = 0.6   # rad/s เมื่อไม่ระบุ speed
    max_distance: float = 3.0      # m ต่อคำสั่ง
    max_angle: float = 720.0       # deg ต่อคำสั่ง
    max_action_time: float = 20.0  # s ต่อคำสั่ง (timeout รวม)


@dataclass
class Plan:
    segments: list = field(default_factory=list)
    notes: list = field(default_factory=list)   # ข้อความแจ้งเมื่อมีการ clamp

    @property
    def duration(self):
        return sum(s[3] for s in self.segments)


LINEAR_DIRS = {
    'forward': (1.0, 0.0),
    'backward': (-1.0, 0.0),
    'left': (0.0, 1.0),
    'right': (0.0, -1.0),
    'forward_left': (1.0, 1.0),
    'forward_right': (1.0, -1.0),
    'backward_left': (-1.0, 1.0),
    'backward_right': (-1.0, -1.0),
}


def _clamp_twist(vx, vy, wz, lim):
    """จำกัดขนาด linear (รักษาทิศ) และ angular"""
    notes = []
    mag = math.hypot(vx, vy)
    if mag > lim.max_linear > 0:
        k = lim.max_linear / mag
        vx, vy = vx * k, vy * k
        notes.append(f'ลดความเร็วเชิงเส้นเหลือ {lim.max_linear:g} m/s')
    if abs(wz) > lim.max_angular:
        wz = math.copysign(lim.max_angular, wz)
        notes.append(f'ลดความเร็วเชิงมุมเหลือ {lim.max_angular:g} rad/s')
    return vx, vy, wz, notes


def build_plan(intent, limits=None, dances=None):
    """intent (ผ่าน validate แล้ว) -> Plan

    dances: {name: {"steps": [{"vx":..,"vy":..,"wz":..,"t":..}, ...], "repeat": n}}
    """
    lim = limits or Limits()
    plan = Plan()
    action = intent['action']

    if action == 'stop':
        return plan

    if action in ('move', 'strafe', 'diagonal'):
        dist = float(intent['dist'])
        if dist > lim.max_distance:
            plan.notes.append(f'จำกัดระยะเหลือ {lim.max_distance:g} เมตร')
            dist = lim.max_distance
        speed = min(float(intent.get('speed') or lim.default_linear), lim.max_linear)
        if intent.get('speed') and float(intent['speed']) > lim.max_linear:
            plan.notes.append(f'ลดความเร็วเหลือ {lim.max_linear:g} m/s')
        ux, uy = LINEAR_DIRS[intent['dir']]
        n = math.hypot(ux, uy)
        vx, vy = ux / n * speed, uy / n * speed
        plan.segments.append((vx, vy, 0.0, dist / speed))

    elif action == 'rotate':
        angle = float(intent['angle'])
        if angle > lim.max_angle:
            plan.notes.append(f'จำกัดมุมเหลือ {lim.max_angle:g} องศา')
            angle = lim.max_angle
        w = min(float(intent.get('speed') or lim.default_angular), lim.max_angular)
        if intent.get('speed') and float(intent['speed']) > lim.max_angular:
            plan.notes.append(f'ลดความเร็วเชิงมุมเหลือ {lim.max_angular:g} rad/s')
        sign = 1.0 if intent['dir'] == 'left' else -1.0
        plan.segments.append((0.0, 0.0, sign * w, math.radians(angle) / w))

    elif action == 'dance':
        spec = (dances or {}).get(intent.get('name'))
        if not spec:
            raise ValueError(f'ไม่มีท่าเต้น {intent.get("name")}')
        repeat = max(1, int(spec.get('repeat', 1)))
        clamp_noted = False
        for _ in range(repeat):
            for st in spec.get('steps', []):
                vx, vy, wz, notes = _clamp_twist(
                    float(st.get('vx', 0.0)), float(st.get('vy', 0.0)),
                    float(st.get('wz', 0.0)), lim)
                if notes and not clamp_noted:
                    plan.notes.extend(notes)
                    clamp_noted = True
                t = float(st.get('t', 0.0))
                if t > 0:
                    plan.segments.append((vx, vy, wz, t))
    else:
        raise ValueError(f'action {action} ไม่รู้จัก')

    # timeout รวมของคำสั่ง: ตัดส่วนที่เกิน
    total = 0.0
    clipped = []
    for vx, vy, wz, t in plan.segments:
        if total + t > lim.max_action_time:
            t = lim.max_action_time - total
            if t > 1e-3:
                clipped.append((vx, vy, wz, t))
            plan.notes.append(f'ตัดเวลาคำสั่งเหลือ {lim.max_action_time:g} วินาที')
            break
        clipped.append((vx, vy, wz, t))
        total += t
    plan.segments = clipped
    return plan


def twist_at(plan, elapsed):
    """ความเร็วที่ควรส่ง ณ เวลา elapsed (วินาที) หรือ None ถ้าจบแล้ว"""
    t0 = 0.0
    for vx, vy, wz, t in plan.segments:
        if elapsed < t0 + t:
            return vx, vy, wz
        t0 += t
    return None
