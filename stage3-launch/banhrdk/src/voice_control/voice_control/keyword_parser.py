# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""ชั้นที่ 1: แยกคำสั่งภาษาไทยด้วย keyword/regex (เร็ว, ไม่ต้องใช้ LLM)

parse_command(text) -> dict intent ตาม intent_schema หรือ None ถ้าไม่เข้าใจ
(None = ให้ส่งต่อไป LLM)

กติกาหลัก (สำหรับหุ่นแมคคานัม)
- "หยุด/เบรก/ยกเลิก/stop"                 -> stop (ตรวจเป็นอันดับแรกเสมอ)
- คำของท่าเต้นใน dances.yaml (เต้น, ส่าย…) -> dance
- "หมุน/เลี้ยว/หัน"                         -> rotate  (ซ้าย = ทวนเข็ม)
- "เฉียง/ทแยง"                              -> diagonal
- "สไลด์/เลื่อน/ไถล" หรือ "ไปทางซ้าย/ขวา" -> strafe (ใช้ linear.y)
- "เดินหน้า/ข้างหน้า/ถอยหลัง"               -> move
"""
import re

from .intent_schema import IntentError, validate_intent
from .vision_targets import find_target
from .thai_numbers import _NUMBER_RE as _THAI_NUMBER_RE
from .thai_numbers import convert_thai_numbers

DEFAULT_DANCE_KEYWORDS = {
    'dance': ['เต้น', 'dance'],
    'shake': ['ส่าย', 'shake', 'wiggle'],
}

DEFAULT_PARSER_PARAMS = {
    'dist': 0.5,            # m เมื่อไม่ระบุระยะ
    'angle': 90.0,          # deg เมื่อไม่ระบุมุม
    'small_dist': 0.2,      # m เมื่อพูดว่า "อีกนิด/นิดนึง"
    'small_angle': 30.0,    # deg เมื่อพูดว่า "หมุนนิดนึง"
    'slow_linear': 0.1,     # m/s เมื่อพูดว่า "ช้าๆ"
    'fast_linear': 0.3,     # m/s เมื่อพูดว่า "เร็วๆ"
    'slow_angular': 0.4,    # rad/s
    'fast_angular': 1.0,    # rad/s
}

STOP_RE = re.compile(r'หยุด|พอแล้ว|เบรก|เบรค|ยกเลิก|อย่าขยับ|ห้ามขยับ|stop|halt|cancel|freeze')
# เดินตาม: "เดินตามฉัน", "ตามผมมา", "ตามคน", "follow me" (ไม่ชนกับ "ตามเข็ม" หรือ "ตามหา")
FOLLOW_RE = re.compile(r'(?:เดิน|วิ่ง|ขับ|มา)?ตาม(?!เข็ม|หา)(?:ฉัน|ผม|หนู|เรา|คน|มา|ไป|นี้|ด้วย|$)|follow')
# ตามหา/ค้นหา: ต้องมีชื่อวัตถุตามมาด้วย
FIND_RE = re.compile(r'ตามหา|ค้นหา|มองหา|ไปหา|หาให้|ช่วยหา|^หา|find|search|lookfor|where')
ROTATE_RE = re.compile(r'หมุน|เลี้ยว|หัน|rotate|turn|spin')
DIAG_RE = re.compile(r'เฉียง|ทแยง|แทยง|diagonal')
STRAFE_RE = re.compile(r'สไลด์|สไลท์|สไลค์|สไลด|ไสลด์|สลาย|เลื่อน|ไถล|ขยับข้าง|เดินข้าง|slide|strafe')
FORWARD_RE = re.compile(r'เดินหน้า|ไปข้างหน้า|ข้างหน้า|ไปหน้า|ทางหน้า|ตรงไป|เดินตรง|forward|ahead')
BACKWARD_RE = re.compile(r'ถอยหลัง|ถอย|ข้างหลัง|ไปหลัง|ทางหลัง|backward|reverse|back')
BARE_LR_RE = re.compile(r'(?:ไป|ทาง|ขยับ|เคลื่อน|เดิน|วิ่ง)(?:ทาง)?(?:ด้าน)?(ซ้าย|ขวา)|^(ซ้าย|ขวา)|(?:go|move)?(left|right)')
LEFT_RE = re.compile(r'ซ้าย|ทวนเข็ม|left|counterclockwise|anticlockwise|ccw')
RIGHT_RE = re.compile(r'ขวา|ตามเข็ม|right|clockwise|(?<![a-z])cw')

_NUM = r'(\d+(?:\.\d+)?)'
SPEED_RE = re.compile(rf'(?:ความเร็ว|speed){_NUM}')
CM_RE = re.compile(rf'{_NUM}(?:เซนติเมตร|เซนต์|เซน|ซม\.?|cm|centimet(?:er|re)s?)')
M_RE = re.compile(rf'{_NUM}(?:เมตร|ม\.|meters?|metres?|m(?![a-z]))')
DEG_RE = re.compile(rf'{_NUM}(?:องศา|degrees?|deg)')
TURNS_RE = re.compile(rf'{_NUM}รอบ')
BARE_NUM_RE = re.compile(_NUM)
SLOW_RE = re.compile(r'ช้า|slow')
FAST_RE = re.compile(r'เร็ว|fast|quick')
HALF_TURN_RE = re.compile(r'หันหลัง|กลับหลังหัน|กลับตัว|uturn|u-turn')
FULL_TURN_RE = re.compile(r'รอบตัว|ครบรอบ|360')

# "ไม่ต้องหัน", "โดยไม่หมุน" = ห้ามหมุน -> ตัดทิ้งก่อนตรวจ ROTATE_RE
NEGATED_ROTATE_RE = re.compile(r'(?:แบบ|โดย)?(?:ไม่ต้อง|ไม่|ห้าม|อย่า)(?:หัน|หมุน|เลี้ยว)(?:ตัว|หัว)?')
# "อีกนิด", "นิดนึง", "นิดหน่อย" = ระยะ/มุมสั้น (ใช้เมื่อไม่ระบุตัวเลข)
SMALL_RE = re.compile(r'นิด|หน่อยนึง|เล็กน้อย|bit|little')

_PUNCT_RE = re.compile(r'[\s,!?"\'“”()\[\]]+')


def normalize(text: str) -> str:
    """ตัวพิมพ์เล็ก + ตัดช่องว่าง/เครื่องหมาย (ASR ไทยเว้นวรรคไม่แน่นอน)"""
    return _PUNCT_RE.sub('', text.lower())


def _first_dir(text, left_re=LEFT_RE, right_re=RIGHT_RE):
    """คืน 'left'/'right' ตามคำที่ปรากฏก่อน หรือ None"""
    lm, rm = left_re.search(text), right_re.search(text)
    if lm and rm:
        return 'left' if lm.start() < rm.start() else 'right'
    if lm:
        return 'left'
    if rm:
        return 'right'
    return None


def _match_dance(compact, dance_keywords):
    candidates = []
    for name, words in dance_keywords.items():
        for w in words:
            w = normalize(str(w))
            if w and w in compact:
                # คำยาวกว่าชนะ; ถ้ายาวเท่ากัน ท่าเฉพาะชนะท่า "dance" ทั่วไป
                candidates.append((len(w), name != 'dance', name))
    if not candidates:
        return None
    return max(candidates)[2]


def _extract_dist(t):
    m = CM_RE.search(t)
    if m:
        return float(m.group(1)) / 100.0
    m = M_RE.search(t)
    if m:
        return float(m.group(1))
    m = BARE_NUM_RE.search(t)
    if m:
        return float(m.group(1))
    return None


def _extract_angle(t):
    m = DEG_RE.search(t)
    if m:
        return float(m.group(1))
    m = TURNS_RE.search(t)
    if m:
        return float(m.group(1)) * 360.0
    if HALF_TURN_RE.search(t):
        return 180.0
    if FULL_TURN_RE.search(t):
        return 360.0
    m = BARE_NUM_RE.search(t)
    if m:
        return float(m.group(1))
    return None


# "ตามหาอันนี้", "ไปหาสิ่งนี้", "หาวัตถุนี้ให้หน่อย" -> ใช้วัตถุที่กล้องเห็นตอนนี้
THIS_RE = re.compile(r'(?:อัน|สิ่ง|ของ|ชิ้น|ตัว|วัตถุ|เจ้า)(?:ชิ้น|อัน|ตัว)?(?:นี้|นี่|นั้น|นั่น)|'
                     r'(?:this|that)(?:one|object|thing)?')
# คำเติมท้ายที่ไม่มีความหมายเรื่อง "หาอะไร" (ตัดทิ้งก่อนตัดสินว่าบอกชื่อของหรือยัง)
_FIND_FILLER_RE = re.compile(r'ให้หน่อย|หน่อย|ให้ผม|ให้ฉัน|ให้หนู|ให้|ด้วย|ทีสิ|ที|นะ|ครับ|คะ|ค่ะ|จ้า|จ้ะ|เลย|สิ|ดู|'
                             r'สักอย่าง|อะไรสักอย่าง|สิ่งของ|ของ|วัตถุ|มา|ไป|ช่วย|กัน|please|for me|forme')
# ตามหาแบบ "ชัดว่าเป็นคำสั่ง" (ไม่ใช้ "^หา" เพราะ "หาอะไรกินดี" เป็นคำถาม)
_FIND_CMD_RE = re.compile(r'ตามหา|ค้นหา|มองหา|ไปหา|ช่วยหา|หาให้|^(?:ลูลู่|น้อง|หนู)?หา|find|search|lookfor')
# "...ให้หน่อยได้ไหม" = ขอร้องสุภาพ ไม่ใช่คำถาม
_POLITE_RE = re.compile(r'ได้ไหม|ได้มั้ย|ได้หรือเปล่า|ได้รึเปล่า|ได้ป่ะ|ได้บ่')
_QUESTION_RE = re.compile(r'ไหม|มั้ย|หรือเปล่า|รึเปล่า|อะไร|ยังไง|อย่างไร|ที่ไหน|ตรงไหน|ใคร|เมื่อไร|เมื่อไหร่|ทำไม|\?')


def parse_find_request(text):
    """คำสั่งตามหาที่ "ไม่ได้บอกชื่อของ" -> 'this' (ของที่กล้องเห็นอยู่) | 'ask' (ต้องถามว่าหาอะไร) | None

    ประโยคที่บอกชื่อของแล้ว (เช่น "ตามหาขวด") คืน None ให้ parse_command จัดการตามปกติ
    """
    if not text:
        return None
    compact = _POLITE_RE.sub('', normalize(text))
    if STOP_RE.search(compact):
        return None
    m = _FIND_CMD_RE.search(compact)
    if not m or find_target(compact[m.end():])[0]:
        return None
    rest = compact[m.end():]
    if THIS_RE.search(rest):
        rest = THIS_RE.sub('', rest)
        return 'this' if not _FIND_FILLER_RE.sub('', rest) else None
    if _QUESTION_RE.search(compact):
        return None
    return 'ask' if not _FIND_FILLER_RE.sub('', rest) else None


def parse_command(text, dance_keywords=None, params=None):
    """แปลงประโยคเป็น intent dict หรือ None ถ้าไม่ match"""
    if not text or not text.strip():
        return None
    dance_keywords = dance_keywords or DEFAULT_DANCE_KEYWORDS
    p = dict(DEFAULT_PARSER_PARAMS)
    p.update(params or {})

    compact = normalize(text)

    # 1) หยุด มาก่อนทุกอย่าง
    if STOP_RE.search(compact):
        return {'action': 'stop'}

    # 2) ตามหาวัตถุ / เดินตาม (ใช้กล้อง + YOLO)
    if FIND_RE.search(compact):
        target, _ = find_target(FIND_RE.split(compact, maxsplit=1)[-1]) if FIND_RE.split(compact, maxsplit=1)[-1] else (None, None)
        if target is None:
            target, _ = find_target(compact)
        if target:
            return {'action': 'find', 'target': target}
    follow_obj = re.search(r'ตาม(?!เข็ม|หา)(.+)', compact)
    obj_target = find_target(follow_obj.group(1))[0] if follow_obj else None
    if FOLLOW_RE.search(compact) or obj_target:
        return {'action': 'follow', 'target': obj_target or 'person'}

    # 3) ท่าเต้น (ตรวจก่อนแปลงตัวเลข เช่น "สี่เหลี่ยม" ไม่ให้กลายเป็น "4เหลี่ยม")
    dance = _match_dance(compact, dance_keywords)
    if dance:
        return {'action': 'dance', 'name': dance}

    t = convert_thai_numbers(NEGATED_ROTATE_RE.sub('', compact))
    small = bool(SMALL_RE.search(t))
    default_dist = p['small_dist'] if small else p['dist']
    default_angle = p['small_angle'] if small else p['angle']

    speed = None
    m = SPEED_RE.search(t)
    if m:
        speed = float(m.group(1))
        t = t[:m.start()] + t[m.end():]

    def _speed(kind):
        if speed is not None:
            return speed
        if SLOW_RE.search(t):
            return p[f'slow_{kind}']
        if FAST_RE.search(t):
            return p[f'fast_{kind}']
        return None

    intent = None
    if ROTATE_RE.search(t) or HALF_TURN_RE.search(t):
        intent = {
            'action': 'rotate',
            'dir': _first_dir(t) or 'left',
            'angle': _extract_angle(t) or default_angle,
            'speed': _speed('angular'),
        }
    elif DIAG_RE.search(t):
        fb = 'backward' if (BACKWARD_RE.search(t) or 'หลัง' in t) else 'forward'
        lr = _first_dir(t) or 'left'
        intent = {
            'action': 'diagonal',
            'dir': f'{fb}_{lr}',
            'dist': _extract_dist(t) or default_dist,
            'speed': _speed('linear'),
        }
    elif STRAFE_RE.search(t):
        lr = _first_dir(t)
        if lr is None:
            return None
        intent = {
            'action': 'strafe', 'dir': lr,
            'dist': _extract_dist(t) or default_dist, 'speed': _speed('linear'),
        }
    elif FORWARD_RE.search(t) or BACKWARD_RE.search(t):
        fm, bm = FORWARD_RE.search(t), BACKWARD_RE.search(t)
        if fm and bm:
            direction = 'forward' if fm.start() < bm.start() else 'backward'
        else:
            direction = 'forward' if fm else 'backward'
        intent = {
            'action': 'move', 'dir': direction,
            'dist': _extract_dist(t) or default_dist, 'speed': _speed('linear'),
        }
    else:
        m = BARE_LR_RE.search(t)
        if m:
            word = next(g for g in m.groups() if g)
            lr = 'left' if word in ('ซ้าย', 'left') else 'right'
            intent = {
                'action': 'strafe', 'dir': lr,
                'dist': _extract_dist(t) or default_dist, 'speed': _speed('linear'),
            }

    if intent is None:
        return None
    if intent.get('speed') is None:
        intent.pop('speed', None)
    try:
        return validate_intent(intent, dance_names=set(dance_keywords) | {'dance'})
    except IntentError:
        return None


_NUM_UNIT_RE = re.compile(
    rf'(?:\d+(?:\.\d+)?|{_THAI_NUMBER_RE.pattern}|ครึ่ง)'
    r'(?:เมตร|ม\.|เซนติเมตร|เซนต์|เซน|ซม\.?|องศา|รอบ)?(?:ครึ่ง)?')


def find_keywords(text, dance_keywords=None):
    """คำในประโยคที่ parser ใช้ตัดสิน (สำหรับไฮไลต์บน UI) เรียงตามตำแหน่ง

    คืนเป็นข้อความแบบ normalize (ไม่มีช่องว่าง) — UI ต้องจับคู่โดยไม่สนช่องว่าง
    """
    compact = normalize(text or '')
    if not compact:
        return []
    spans = []
    regexes = [STOP_RE, ROTATE_RE, HALF_TURN_RE, FULL_TURN_RE, DIAG_RE, STRAFE_RE,
               FORWARD_RE, BACKWARD_RE, LEFT_RE, RIGHT_RE, SLOW_RE, FAST_RE, SMALL_RE,
               _NUM_UNIT_RE]
    for rx in regexes:
        spans += [(m.start(), m.end()) for m in rx.finditer(compact) if m.end() > m.start()]
    for words in (dance_keywords or DEFAULT_DANCE_KEYWORDS).values():
        for w in words:
            w = normalize(str(w))
            start = compact.find(w) if w else -1
            while start >= 0:
                spans.append((start, start + len(w)))
                start = compact.find(w, start + 1)
    # รวมช่วงที่ซ้อนกัน
    spans.sort()
    merged = []
    for a, b in spans:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    out = []
    for a, b in merged:
        w = compact[a:b]
        if w not in out:
            out.append(w)
    return out
