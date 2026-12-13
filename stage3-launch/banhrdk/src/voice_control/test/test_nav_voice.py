# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""คำสั่งเสียงนำทาง: แปลงประโยคเป็น /nav/cmd ตัวเดียวกับปุ่มบนหน้าเว็บ"""
from voice_control.keyword_parser import parse_command
from voice_control.nav_voice import answer, decide, match_name, parse, resolve_pending

NAV_READY = {'mode': 'navigation', 'stack': 'ready', 'map': 'บ้าน', 'maps': ['บ้าน'],
             'waypoints': {'โต๊ะ': {}, 'ประตู': {}, 'ห้องครัว': {}}, 'robot': [1.0, 2.0, 0.0]}
MAPPING = {'mode': 'mapping', 'stack': 'ready', 'maps': ['บ้าน'], 'waypoints': {'โต๊ะ': {}},
           'robot': [0.5, 0.1, 0.0]}
IDLE = {'mode': 'idle', 'stack': 'stopped', 'maps': [], 'waypoints': {}}


def d(text, nav):
    """เหมือน intent_node: ส่งผลของ keyword parser เดิมเข้าไปด้วย"""
    return decide(text, nav, parse_command(text, {}, {}))


# ---------------------------------------------------------------- สร้าง/บันทึกแผนที่
def test_map_start_same_as_button():
    for t in ('สร้างแผนที่', 'เริ่มสร้างแผนที่', 'ช่วยสร้างแผนที่หน่อยครับ', 'สร้าง แผนที่ ใหม่'):
        a = d(t, IDLE)
        assert a.cmd == {'op': 'mode', 'mode': 'mapping'}, t
    assert d('สร้างแผนที่', MAPPING).cmd is None            # เปิดอยู่แล้ว ไม่สั่งซ้ำ


def test_map_save():
    a = d('บันทึกแผนที่ชื่อ ห้องนอน', MAPPING)
    assert a.cmd == {'op': 'save_map', 'name': 'ห้องนอน'}
    a = d('บันทึกแผนที่ชื่อ บ้าน', MAPPING)                   # ชื่อซ้ำ -> ถามก่อน
    assert a.cmd is None and a.pending['action'].cmd == {'op': 'save_map', 'name': 'บ้าน'}
    assert d('บันทึกแผนที่', MAPPING).cmd is None              # ไม่มีชื่อ -> ถามชื่อ
    assert d('บันทึกแผนที่ชื่อ บ้าน', NAV_READY).cmd is None   # ไม่ได้อยู่โหมดสร้างแผนที่


# ---------------------------------------------------------------- บันทึกจุด
def test_save_waypoint_phrases():
    for t in ('ตรงนี้คือโซฟา', 'บันทึกจุดนี้ว่าโซฟา', 'จำตรงนี้ว่าโซฟา', 'ตรงนี้ คือ โซฟา ครับ', 'ปักหมุดตรงนี้ว่าโซฟา'):
        a = d(t, NAV_READY)
        assert a.cmd == {'op': 'save_waypoint', 'name': 'โซฟา'}, t


def test_save_waypoint_duplicate_asks_first():
    a = d('ตรงนี้คือโต๊ะ', NAV_READY)
    assert a.cmd is None and a.pending['kind'] == 'confirm'
    assert resolve_pending('ใช่', a.pending, NAV_READY).cmd == {'op': 'save_waypoint', 'name': 'โต๊ะ'}
    assert resolve_pending('ไม่', a.pending, NAV_READY).cmd is None
    assert resolve_pending('ไปห้องครัว', a.pending, NAV_READY) == 'drop'   # พูดเรื่องอื่น -> ทำตามปกติ
    # เขียนวรรณยุกต์ต่าง (ASR) ก็นับว่าซ้ำ และใช้ชื่อเดิม
    a = d('ตรงนี้คือโตะ', NAV_READY)
    assert a.pending['action'].cmd['name'] == 'โต๊ะ'


def test_save_waypoint_needs_pose_and_stack():
    assert d('ตรงนี้คือโต๊ะ', IDLE).cmd is None
    nav = dict(NAV_READY, robot=None)
    assert d('ตรงนี้คือโซฟา', nav).cmd is None


def test_save_waypoint_during_mapping():
    a = d('ตรงนี้คือโซฟา', MAPPING)
    assert a.cmd == {'op': 'save_waypoint', 'name': 'โซฟา'} and 'บันทึกแผนที่' in a.say


# ---------------------------------------------------------------- ไปที่จุด
def test_goto_phrases():
    for t in ('ไปหาโต๊ะ', 'เดินไปที่โต๊ะ', 'ไปโต๊ะ', 'ไป หา โต๊ะ ครับ', 'ไปโตะ', 'ช่วยพาไปที่โต๊ะหน่อย'):
        a = d(t, NAV_READY)
        assert a.cmd == {'op': 'goto', 'name': 'โต๊ะ'}, t
        assert a.say == 'กำลังไปโต๊ะครับ'


def test_goto_works_while_mapping():
    assert d('ไปหาโต๊ะ', MAPPING).cmd == {'op': 'goto', 'name': 'โต๊ะ'}


def test_goto_not_ready_tells_user():
    nav = dict(NAV_READY, stack='starting')
    a = d('ไปหาโต๊ะ', nav)
    assert a.cmd is None and 'รอ' in a.say
    a = d('ไปหาโต๊ะ', dict(NAV_READY, mode='idle', stack='stopped'))
    assert a.cmd is None and 'ยังไม่เปิด' in a.say


def test_goto_unknown_name():
    a = d('ไปที่ห้องน้ำ', NAV_READY)
    assert a.cmd is None and a.say.startswith('ไม่พบจุดชื่อห้องน้ำ') and 'โต๊ะ' in a.say
    # "ไปหา<ของ>" ที่ไม่ใช่ชื่อจุด -> ตามหาวัตถุด้วยกล้องแบบเดิม
    assert d('ไปหาขวดน้ำ', NAV_READY) is None
    assert d('ไปหาโต๊ะ', IDLE) is None                      # ไม่มีจุด "โต๊ะ" -> ตามหาโต๊ะด้วยกล้อง


def test_goto_ambiguous_asks():
    nav = dict(NAV_READY, waypoints={'โต๊ะทำงาน': {}, 'โต๊ะกินข้าว': {}, 'ประตู': {}})
    a = d('ไปโต๊ะ', nav)
    assert a.cmd is None and a.pending['kind'] == 'choose' and set(a.pending['cands']) == {'โต๊ะทำงาน', 'โต๊ะกินข้าว'}
    assert resolve_pending('โต๊ะกินข้าว', a.pending, nav).cmd == {'op': 'goto', 'name': 'โต๊ะกินข้าว'}
    assert resolve_pending('ไปโต๊ะทำงาน', a.pending, nav).cmd == {'op': 'goto', 'name': 'โต๊ะทำงาน'}
    assert resolve_pending('ใช่', a.pending, nav) == 'drop'             # สองตัวเลือก "ใช่" ไม่พอ


def test_goto_weak_match_confirms_not_guess():
    nav = dict(NAV_READY, waypoints={'โต๊ะทำงาน': {}, 'ประตู': {}})
    a = d('ไปโต๊ะ', nav)
    assert a.cmd is None and a.pending['cands'] == ['โต๊ะทำงาน']
    assert resolve_pending('ใช่ครับ', a.pending, nav).cmd == {'op': 'goto', 'name': 'โต๊ะทำงาน'}


def test_movement_commands_untouched():
    for t in ('ไปข้างหน้า', 'เดินไปข้างหน้า 1 เมตร', 'ไปทางซ้าย', 'ถอยหลัง', 'หมุนซ้าย'):
        assert d(t, NAV_READY) is None, t
    # จุดชื่อ "หน้าบ้าน" ยังไปได้ แม้ขึ้นต้นด้วยคำบอกทิศ
    nav = dict(NAV_READY, waypoints={'หน้าบ้าน': {}})
    assert d('ไปหน้าบ้าน', nav).cmd == {'op': 'goto', 'name': 'หน้าบ้าน'}
    nav = dict(NAV_READY, waypoints={'ที่นอน': {}})
    assert d('ไปที่นอน', nav).cmd == {'op': 'goto', 'name': 'ที่นอน'}


def test_stop_not_handled_here():
    for t in ('หยุด', 'ยกเลิก'):
        assert parse(t) is None


def test_chat_not_hijacked():
    for t in ('ไปนอนได้แล้ว', 'สวัสดีครับ', 'วันนี้อากาศดีไหม', 'ขอบคุณครับ', 'เต้นหน่อย'):
        assert d(t, NAV_READY) is None, t


# ---------------------------------------------------------------- รายชื่อจุด
def test_list():
    a = d('มีจุดอะไรบ้าง', NAV_READY)
    assert a.cmd is None and 'โต๊ะ' in a.say and 'ห้องครัว' in a.say and '3' in a.say
    assert 'ยังไม่มีจุด' in d('มีจุดอะไรบ้าง', IDLE).say
    assert d('ไปที่ไหนได้บ้าง', NAV_READY) is not None


def test_match_and_answer_helpers():
    assert match_name('โตะ', ['โต๊ะ', 'ประตู']) == ('exact', ['โต๊ะ'])
    assert match_name('ห้องครัว', ['ห้อง ครัว']) == ('exact', ['ห้อง ครัว'])
    assert match_name('xyz', ['โต๊ะ'])[0] == 'none'
    assert answer('ใช่ครับ') == 'yes' and answer('ไม่เอา') == 'no' and answer('ไปห้องครัว') is None
