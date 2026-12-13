# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""คำสั่งเสียงสำหรับแผนที่/จุด/นำทาง (ฟังก์ชันล้วน ไม่ใช้ ROS -> ทดสอบได้)

แปลงประโยคเป็น JSON ตัวเดียวกับที่ปุ่มบนหน้าเว็บส่งเข้า /nav/cmd (ไม่มี logic นำทางซ้ำในนี้):
  "สร้างแผนที่" / "เริ่มสร้างแผนที่"           -> {"op":"mode","mode":"mapping"}
  "บันทึกแผนที่ชื่อ บ้าน"                      -> {"op":"save_map","name":"บ้าน"}
  "ตรงนี้คือโต๊ะ" / "บันทึกจุดนี้ว่าโต๊ะ"       -> {"op":"save_waypoint","name":"โต๊ะ"}   (ชื่อซ้ำ -> ถามก่อน)
  "ไปหาโต๊ะ" / "เดินไปที่โต๊ะ" / "ไปโต๊ะ"       -> {"op":"goto","name":"โต๊ะ"}            (ไม่แน่ใจ -> ถามก่อน)
  "มีจุดอะไรบ้าง"                              -> ตอบรายชื่อจุด
"หยุด"/"ยกเลิก" ไม่อยู่ในนี้ — intent_node จัดการก่อนทุกอย่างเหมือนเดิม

decide() คืน Action หรือ None (None = ไม่ใช่คำสั่งนำทาง -> ให้ keyword/AI เดิมทำต่อ)
"""
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Optional

NAME_RE = re.compile(r'^[\w฀-๿\- ]{1,40}$')       # ต้องตรงกับ nav_node.clean_name
READY = ('ready', 'external')

_SPACE_RE = re.compile(r'[\s\.,!?"\'“”]+')
_LEAD = re.compile(r'^(?:เฮ้|นี่|ลูลู่|ลูลู|น้อง|หุ่น(?:ยนต์)?|ช่วย|กรุณา|ขอ|ลอง)+')
_TAIL = re.compile(r'(?:ครับผม|ครับ|คับ|ค่ะ|คะ|ค่า|นะ|น่ะ|หน่อย|ที|ด้วย|จ้า|จ้ะ|เลย|ได้ไหม|ได้มั้ย|ได้ป่ะ|ไหม|มั้ย|ซิ|สิ|โว้ย|เถอะ)+$')

MAP_START_RE = re.compile(r'^(?:เริ่ม|เปิด(?:โหมด)?)?(?:สร้าง|ทำ)แผนที่(?:ใหม่)?$')
MAP_SAVE_RE = re.compile(r'^(?:บันทึก|เซฟ|save|เก็บ)แผนที่(?:นี้|ไว้)?(?:ชื่อ|ว่า|เป็น|โดยใช้ชื่อ)?(?P<name>.*)$')
WP_SAVE_RES = [
    re.compile(r'^(?:ตรงนี้|ที่นี่|ที่นี้|จุดนี้|ตรงนี้นะ)(?:คือ|ชื่อ|เป็น|เรียกว่า)(?P<name>.+)$'),
    re.compile(r'^(?:บันทึก|จำ|เซฟ|ปัก|ปักหมุด)(?:จุด|ตำแหน่ง|ที่)?(?:นี้|ตรงนี้|ที่นี่)?(?:ว่า|ชื่อ|เป็น|ไว้ว่า)(?P<name>.+)$'),
    re.compile(r'^(?:ตั้งชื่อ)(?:จุด|ตำแหน่ง)?(?:นี้|ตรงนี้)(?:ว่า)?(?P<name>.+)$'),
]
LIST_RES = [
    re.compile(r'(?:จุด|สถานที่|ตำแหน่ง)(?:ที่บันทึก(?:ไว้)?)?(?:อะไร|ไหน)(?:บ้าง)'),
    re.compile(r'^(?:มี|บันทึก|จำ)(?:จุด|สถานที่|ที่)(?:อะไร|ไหน)'),
    re.compile(r'ไป(?:ที่)?ไหนได้(?:บ้าง)?'),
]
GOTO_RE = re.compile(r'^(?P<pre>(?:เดิน|วิ่ง|พา(?:ผม)?|กลับ)?ไป)(?P<via>หา|ที่|ยัง)?(?P<name>.+)$')
YES_RE = re.compile(r'^(?:ใช่|ช่าย|ใช่แล้ว|ถูก(?:ต้อง)?|ตกลง|โอเค|ok|okay|ได้|ได้เลย|เอา|เอาเลย|ทับ|ทับเลย|ยืนยัน|แม่น|ไปเลย|จัดไป)$')
NO_RE = re.compile(r'^(?:ไม่|ไม่ใช่|ไม่เอา|ไม่ต้อง|ยกเลิก|อย่า|ไม่ทับ|เปล่า|ผิด)$')


_LATIN_GAP = re.compile(r'(?<=[a-z0-9])\0+(?=[a-z0-9])')
_TONES = re.compile(r'[่้๊๋็์ํ]')


@dataclass
class Action:
    say: str                                   # พูด/แสดงบนจอ
    label: str                                 # ป้ายสั้นบนหน้าเว็บ
    cmd: Optional[dict] = None                 # JSON ที่ส่งเข้า /nav/cmd (เหมือนปุ่ม)
    pending: Optional[dict] = None             # รอคำตอบ (ใช่/ไม่ หรือเลือกชื่อ)
    extra: dict = field(default_factory=dict)


def clean(text):
    """ตัดช่องว่าง เครื่องหมาย คำขึ้นต้น/ลงท้ายสุภาพ"""
    t = (text or '').lower()
    t = _LATIN_GAP.sub(' ', _SPACE_RE.sub(lambda m: '\0' if m.group().isspace() else '', t))
    t = t.replace('\0', '')                    # เว้นวรรคเก็บไว้เฉพาะระหว่างคำอังกฤษ ("living room")
    for _ in range(2):
        t = _LEAD.sub('', t)
        t = _TAIL.sub('', t)
    return t


def key(name):
    """รูปที่ใช้เทียบชื่อ: ไม่สนช่องว่าง วรรณยุกต์ ตัวพิมพ์ ("โตะ" = "โต๊ะ")"""
    return _TONES.sub('', _SPACE_RE.sub('', (name or '').lower()))


def clean_name(raw):
    """ชื่อจุด/แผนที่จากประโยค -> ชื่อที่บันทึก (ตัดคำสุภาพท้าย) หรือ '' ถ้าใช้ไม่ได้"""
    n = _TAIL.sub('', raw or '').strip(' -')
    return n if n and NAME_RE.match(n) and not n.startswith('_') else ''


def match_name(query, names, good=0.85, weak=0.6, margin=0.1):
    """เทียบ query กับชื่อจุดที่มี -> (สถานะ, [ชื่อที่เป็นไปได้ เรียงดีสุดก่อน])

    exact = ชื่อตรงกัน (ไม่สนช่องว่าง/วรรณยุกต์) · good = ใกล้มากและไม่มีชื่ออื่นสูสี
    ambiguous = มีหลายชื่อสูสี · weak = ใกล้พอสมควรชื่อเดียว (ต้องถามยืนยัน) · none = ไม่ใกล้เลย
    """
    q = key(query)
    if not q or not names:
        return 'none', []
    exact = [n for n in names if key(n) == q]
    if len(exact) == 1:
        return 'exact', exact
    scored = []
    for n in names:
        k = key(n)
        s = SequenceMatcher(None, q, k).ratio()
        if min(len(q), len(k)) >= 2 and (q in k or k in q):
            s = max(s, 0.8)                     # "โต๊ะ" vs "โต๊ะทำงาน" -> ใกล้ แต่ยังต้องถาม
        scored.append((s, n))
    scored.sort(key=lambda x: -x[0])
    best = scored[0][0]
    if best < weak:
        return 'none', []
    close = [n for s, n in scored if s >= max(weak, best - margin)][:3]
    if len(close) > 1:
        return 'ambiguous', close
    return ('good' if best >= good else 'weak'), close


def parse(text):
    """ประโยค -> dict คำสั่ง (ยังไม่ดูสถานะระบบ) หรือ None"""
    t = clean(text)
    if not t:
        return None
    if MAP_START_RE.match(t):
        return {'kind': 'map_start'}
    m = MAP_SAVE_RE.match(t)
    if m:
        return {'kind': 'map_save', 'name': m.group('name')}
    for r in WP_SAVE_RES:
        m = r.match(t)
        if m:
            return {'kind': 'wp_save', 'name': m.group('name')}
    if any(r.search(t) for r in LIST_RES):
        return {'kind': 'list'}
    m = GOTO_RE.match(t)
    if m:      # "ไปข้างหน้า" ก็ผ่านตรงนี้ — decide() ปล่อยให้ keyword เดิมทำ ถ้าไม่ใช่ชื่อจุด
        return {'kind': 'goto', 'name': m.group('name'), 'via': m.group('via') or '',
                'explicit': bool(m.group('via')) or m.group('pre') != 'ไป'}
    return None


def answer(text):
    """คำตอบตอนรอยืนยัน -> 'yes' | 'no' | None"""
    t = clean(text)
    if YES_RE.match(t):
        return 'yes'
    if NO_RE.match(t):
        return 'no'
    return None


def _join(names):
    names = list(names)
    if len(names) <= 1:
        return ''.join(names)
    return ', '.join(names[:-1]) + ' และ ' + names[-1]


def _nav_not_ready(nav):
    mode, stack = nav.get('mode'), nav.get('stack')
    if stack in ('starting',) or nav.get('busy'):
        return 'ระบบนำทางกำลังเปิดอยู่ รอสักครู่แล้วสั่งใหม่นะครับ'
    if mode in (None, 'idle'):
        return 'ระบบนำทางยังไม่เปิดครับ พูดว่า สร้างแผนที่ หรือกดปุ่มนำทางบนหน้าเว็บก่อนครับ'
    return f'ระบบนำทางยังไม่พร้อมครับ ({nav.get("stack_note") or stack})'


def goto_action(name, nav):
    """ไปจุดชื่อ name (ชื่อที่ตรวจแล้วว่ามีจริง)"""
    if nav.get('stack') not in READY:
        return Action(_nav_not_ready(nav), f'ไป{name} · ระบบยังไม่พร้อม')
    return Action(f'กำลังไป{name}ครับ', f'นำทาง · ไป{name}', cmd={'op': 'goto', 'name': name})


def decide(text, nav_state, kw_intent=None):
    """ตัดสินใจจากประโยค + สถานะ /nav/state (+ ผลของ keyword parser เดิม) -> Action หรือ None"""
    p = parse(text)
    if p is None:
        return None
    nav = nav_state or {}
    kind = p['kind']
    wps = list((nav.get('waypoints') or {}).keys())
    mode, stack = nav.get('mode'), nav.get('stack')

    if kind == 'map_start':
        if not nav:
            return Action('ระบบแผนที่ไม่ได้เปิดครับ (ไม่มี nav_node)', 'สร้างแผนที่ · ไม่มีระบบ')
        if mode == 'mapping' and stack in ('starting', 'ready'):
            return Action('กำลังสร้างแผนที่อยู่แล้วครับ', 'สร้างแผนที่ · เปิดอยู่แล้ว')
        if nav.get('busy'):
            return Action(f'รอสักครู่ครับ ระบบกำลัง{nav["busy"]}', 'สร้างแผนที่ · รอ')
        return Action('เริ่มสร้างแผนที่ครับ รอสักครู่ แล้วขับผมไปรอบๆ ได้เลยครับ', 'นำทาง · เริ่มสร้างแผนที่',
                      cmd={'op': 'mode', 'mode': 'mapping'})

    if kind == 'map_save':
        name = clean_name(p['name'])
        if not p['name']:
            return Action('จะให้ตั้งชื่อแผนที่ว่าอะไรครับ เช่น บันทึกแผนที่ชื่อ บ้าน', 'บันทึกแผนที่ · ไม่มีชื่อ')
        if not name:
            return Action(f'ชื่อแผนที่ {p["name"]} ใช้ไม่ได้ครับ ลองชื่อสั้นๆ ไม่มีเครื่องหมายครับ', 'บันทึกแผนที่ · ชื่อผิด')
        if mode != 'mapping':
            return Action('ต้องอยู่ในโหมดสร้างแผนที่ก่อนครับ พูดว่า สร้างแผนที่', 'บันทึกแผนที่ · ไม่ได้สร้างแผนที่อยู่')
        if stack != 'ready' or nav.get('busy'):
            return Action('ระบบสร้างแผนที่ยังไม่พร้อมครับ รอสักครู่', 'บันทึกแผนที่ · รอ')
        act = Action(f'กำลังบันทึกแผนที่ {name} ครับ', f'นำทาง · บันทึกแผนที่ {name}',
                     cmd={'op': 'save_map', 'name': name})
        if any(key(m) == key(name) for m in nav.get('maps') or []):
            return Action(f'มีแผนที่ชื่อ {name} อยู่แล้ว จะบันทึกทับไหมครับ ตอบ ใช่ หรือ ไม่',
                          f'บันทึกแผนที่ {name} · ถามก่อนทับ', pending={'kind': 'confirm', 'action': act})
        return act

    if kind == 'wp_save':
        name = clean_name(p['name'])
        if not name:
            return Action(f'ชื่อจุด {p["name"]} ใช้ไม่ได้ครับ ลองชื่อสั้นๆ ครับ', 'บันทึกจุด · ชื่อผิด')
        if mode in (None, 'idle') or stack not in READY:
            return Action('ต้องสร้างแผนที่หรือเปิดนำทางก่อนครับ ผมถึงจะรู้ว่าตรงนี้คือที่ไหน', 'บันทึกจุด · ระบบยังไม่พร้อม')
        if not nav.get('robot'):
            return Action('ผมยังไม่รู้ตำแหน่งตัวเองบนแผนที่ครับ รอสักครู่แล้วลองใหม่', 'บันทึกจุด · ไม่รู้ตำแหน่ง')
        tail = ' อย่าลืมบันทึกแผนที่ด้วยนะครับ' if mode == 'mapping' else ''
        same = [w for w in wps if key(w) == key(name)]
        target = same[0] if same else name
        act = Action(f'จำจุด{target}แล้วครับ{tail}', f'นำทาง · บันทึกจุด {target}',
                     cmd={'op': 'save_waypoint', 'name': target})
        if same:
            return Action(f'มีจุดชื่อ{target}อยู่แล้ว จะย้ายมาตรงนี้ไหมครับ ตอบ ใช่ หรือ ไม่',
                          f'บันทึกจุด {target} · ถามก่อนทับ', pending={'kind': 'confirm', 'action': act})
        return act

    if kind == 'list':
        if not wps:
            return Action('ยังไม่มีจุดที่บันทึกไว้ครับ ไปยืนตรงที่ต้องการแล้วพูดว่า ตรงนี้คือ ตามด้วยชื่อครับ',
                          'นำทาง · ยังไม่มีจุด')
        return Action(f'มี {len(wps)} จุดครับ: {_join(wps)}', f'นำทาง · มี {len(wps)} จุด')

    # goto
    raw = p['name']
    status, cands = match_name(p['via'] + raw, wps) if p['via'] else ('none', [])
    if status != 'exact':                  # "ไปที่นอน" = จุด "ที่นอน" ก่อน, ไม่งั้นตัด "ที่" ออก
        status, cands = match_name(raw, wps)
    if status in ('exact', 'good'):
        return goto_action(cands[0], nav)
    kw_other = kw_intent is not None and kw_intent.get('action') != 'find'
    if status in ('ambiguous', 'weak'):
        if kw_other:                       # "ไปข้างหน้า" ฯลฯ ที่บังเอิญคล้ายชื่อจุด -> ขยับตามเดิม
            return None
        q = (f'หมายถึง{cands[0]}ใช่ไหมครับ' if len(cands) == 1
             else f'หมายถึง{" หรือ ".join(cands)} ครับ')
        return Action(q, f'ไป{raw} · ถามยืนยัน', pending={'kind': 'choose', 'cands': cands})
    if kw_intent is not None:              # ไม่มีจุดชื่อนี้ -> ตามหาวัตถุ/ขยับ แบบเดิม
        return None
    if not p['explicit']:                  # "ไปนอน" ฯลฯ = คุยทั่วไป
        return None
    have = f' จุดที่มีคือ {_join(wps)}' if wps else ' ยังไม่มีจุดที่บันทึกไว้เลยครับ'
    return Action(f'ไม่พบจุดชื่อ{raw}ครับ{have}', f'ไป{raw} · ไม่พบจุด')


def resolve_pending(text, pending, nav_state):
    """ตอบคำถามที่ค้างอยู่ -> Action (ทำตามคำตอบ) | 'drop' (ไม่ใช่คำตอบ ให้ประมวลผลประโยคตามปกติ)"""
    ans = answer(text)
    if pending['kind'] == 'confirm':
        if ans == 'yes':
            return pending['action']
        if ans == 'no':
            return Action('ไม่ทับครับ', 'ยกเลิก')
        return 'drop'
    # choose
    cands = pending['cands']
    if ans == 'yes' and len(cands) == 1:
        return goto_action(cands[0], nav_state or {})
    if ans == 'no':
        return Action('โอเคครับ ไม่ไปครับ', 'ยกเลิก')
    t = clean(text)
    m = GOTO_RE.match(t)
    status, picked = match_name(m.group('name') if m else t, cands)
    if status in ('exact', 'good'):
        return goto_action(picked[0], nav_state or {})
    return 'drop'
