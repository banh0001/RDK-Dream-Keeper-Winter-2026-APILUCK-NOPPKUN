# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""Schema ของ intent, การตรวจสอบ และการสร้างข้อความตอบกลับภาษาไทย

intent = {
    "action": "move|strafe|diagonal|rotate|dance|stop",
    "dir":    ดูตาราง VALID_DIRS,
    "dist":   เมตร   (move/strafe/diagonal),
    "angle":  องศา   (rotate),
    "speed":  m/s หรือ rad/s (ไม่บังคับ),
    "name":   ชื่อท่าเต้น (dance),
    "target": ชื่อคลาส COCO (follow/find) เช่น "person", "bottle",
}
"""
import json
import math

ACTIONS = ('move', 'strafe', 'diagonal', 'rotate', 'dance', 'stop', 'follow', 'find')
# follow / find ทำโดย behavior_node (ใช้ YOLO + ไลดาร์) ไม่ใช่ executor_node
BEHAVIOR_ACTIONS = ('follow', 'find')

VALID_DIRS = {
    'move': ('forward', 'backward'),
    'strafe': ('left', 'right'),
    'diagonal': ('forward_left', 'forward_right', 'backward_left', 'backward_right'),
    'rotate': ('left', 'right'),
}

DEFAULT_DIR = {
    'move': 'forward',
    'strafe': 'left',
    'diagonal': 'forward_left',
    'rotate': 'left',
}

DIR_TH = {
    'forward': 'เดินหน้า',
    'backward': 'ถอยหลัง',
    'left': 'ซ้าย',
    'right': 'ขวา',
    'forward_left': 'เฉียงหน้าซ้าย',
    'forward_right': 'เฉียงหน้าขวา',
    'backward_left': 'เฉียงหลังซ้าย',
    'backward_right': 'เฉียงหลังขวา',
}

# ขอบเขตกว้างๆ สำหรับตรวจผลจาก LLM (การ clamp จริงทำใน executor ตาม parameter)
MAX_DIST = 10.0
MAX_ANGLE = 1080.0
MAX_SPEED = 5.0


class IntentError(ValueError):
    pass


def _num(value, field, lo, hi):
    if isinstance(value, bool):
        raise IntentError(f'{field} ต้องเป็นตัวเลข')
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise IntentError(f'{field} ต้องเป็นตัวเลข') from None
    if not math.isfinite(v) or v < lo or v > hi:
        raise IntentError(f'{field}={value} อยู่นอกช่วง [{lo}, {hi}]')
    return v


def validate_intent(data, dance_names=None, defaults=None):
    """ตรวจและทำให้ intent อยู่ในรูปมาตรฐาน คืน dict ใหม่ หรือ raise IntentError

    data อาจเป็น dict หรือ JSON string
    defaults: {"dist": m, "angle": deg} ใช้เมื่อไม่ระบุ
    """
    defaults = defaults or {}
    if isinstance(data, (str, bytes)):
        try:
            data = json.loads(data)
        except json.JSONDecodeError as e:
            raise IntentError(f'JSON ไม่ถูกต้อง: {e}') from None
    if not isinstance(data, dict):
        raise IntentError('intent ต้องเป็น JSON object')

    action = str(data.get('action', '')).strip().lower()
    if action not in ACTIONS:
        raise IntentError(f'action "{action}" ไม่รู้จัก')

    out = {'action': action}
    if action == 'stop':
        return out

    if action in BEHAVIOR_ACTIONS:
        from .vision_targets import normalize_target
        raw = data.get('target') or ('person' if action == 'follow' else None)
        target = normalize_target(raw)
        if target is None:
            raise IntentError(f'ไม่รู้จักวัตถุ "{raw}" (รู้จัก 80 ชนิดของ COCO)')
        out['target'] = target
        return out

    if action == 'dance':
        name = str(data.get('name') or 'dance').strip()
        if dance_names is not None and name not in dance_names:
            raise IntentError(f'ไม่มีท่าเต้นชื่อ "{name}"')
        out['name'] = name
        return out

    direction = data.get('dir')
    direction = DEFAULT_DIR[action] if direction in (None, '') else str(direction).strip().lower()
    if direction not in VALID_DIRS[action]:
        raise IntentError(f'dir "{direction}" ใช้กับ {action} ไม่ได้')
    out['dir'] = direction

    if action == 'rotate':
        angle = data.get('angle')
        out['angle'] = _num(defaults.get('angle', 90.0) if angle is None else angle,
                            'angle', 0.0, MAX_ANGLE)
        if out['angle'] == 0:
            raise IntentError('angle ต้องมากกว่า 0')
    else:
        dist = data.get('dist')
        out['dist'] = _num(defaults.get('dist', 0.5) if dist is None else dist,
                           'dist', 0.0, MAX_DIST)
        if out['dist'] == 0:
            raise IntentError('dist ต้องมากกว่า 0')

    if data.get('speed') is not None:
        speed = _num(data['speed'], 'speed', 0.0, MAX_SPEED)
        if speed > 0:
            out['speed'] = speed
    return out


def _th(en):
    from .vision_targets import th_name
    return th_name(en)


def _fmt(v):
    return f'{v:g}' if abs(v - round(v)) > 1e-9 else str(int(round(v)))


def describe_intent(intent, dance_titles=None):
    """ข้อความภาษาไทยสั้นๆ สำหรับตอบผู้ใช้"""
    a = intent.get('action')
    if a == 'stop':
        return 'หยุดแล้วครับ'
    if a == 'follow':
        if intent.get('target', 'person') == 'person':
            return 'ได้เลย ผมจะเดินตามคุณครับ'
        return f'ได้เลย ผมจะตาม{_th(intent["target"])}ครับ'
    if a == 'find':
        return f'กำลังหา{_th(intent["target"])}ครับ'
    if a == 'dance':
        title = (dance_titles or {}).get(intent.get('name'), intent.get('name'))
        return f'ได้เลย เต้นท่า{title}ครับ'
    if a == 'move':
        return f'{DIR_TH[intent["dir"]]} {_fmt(intent["dist"])} เมตรครับ'
    if a == 'strafe':
        return f'สไลด์{DIR_TH[intent["dir"]]} {_fmt(intent["dist"])} เมตรครับ'
    if a == 'diagonal':
        return f'วิ่ง{DIR_TH[intent["dir"]]} {_fmt(intent["dist"])} เมตรครับ'
    if a == 'rotate':
        return f'หมุน{DIR_TH[intent["dir"]]} {_fmt(intent["angle"])} องศาครับ'
    return 'ไม่เข้าใจคำสั่ง'


def intent_label(intent, dance_titles=None):
    """ป้ายสั้นสำหรับ UI เช่น หมุนขวา 90°, เดินหน้า 1 ม."""
    a = (intent or {}).get('action')
    if a == 'stop':
        return 'หยุด'
    if a == 'follow':
        return f'เดินตาม{_th(intent.get("target", "person"))}'
    if a == 'find':
        return f'ตามหา{_th(intent["target"])}'
    if a == 'dance':
        title = (dance_titles or {}).get(intent.get('name'), intent.get('name'))
        return f'เต้น · {title}'
    if a == 'move':
        return f'{DIR_TH[intent["dir"]]} {_fmt(intent["dist"])} ม.'
    if a == 'strafe':
        return f'สไลด์{DIR_TH[intent["dir"]]} {_fmt(intent["dist"])} ม.'
    if a == 'diagonal':
        return f'{DIR_TH[intent["dir"]]} {_fmt(intent["dist"])} ม.'
    if a == 'rotate':
        return f'หมุน{DIR_TH[intent["dir"]]} {_fmt(intent["angle"])}°'
    return 'ไม่เข้าใจ'
