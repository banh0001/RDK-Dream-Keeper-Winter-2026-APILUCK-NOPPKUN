# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
import pytest

from voice_control.keyword_parser import parse_command
from voice_control.thai_numbers import convert_thai_numbers

DANCES = {
    'dance': ['เต้น', 'dance'],
    'shake': ['ส่าย', 'shake'],
    'square': ['สี่เหลี่ยม', 'square'],
    'circle': ['วงกลม', 'circle'],
}


def p(text):
    return parse_command(text, dance_keywords=DANCES)


# (ประโยค, intent ที่คาดหวัง) — ตรวจเฉพาะ key ที่ระบุ
CASES = [
    # หยุด
    ('หยุด', {'action': 'stop'}),
    ('หยุดเดี๋ยวนี้เลย', {'action': 'stop'}),
    ('เบรก ๆ', {'action': 'stop'}),
    ('ยกเลิกคำสั่ง', {'action': 'stop'}),
    ('stop', {'action': 'stop'}),
    ('หยุดหมุนได้แล้ว', {'action': 'stop'}),
    # เดินหน้า / ถอยหลัง
    ('ไปข้างหน้า 1 เมตร', {'action': 'move', 'dir': 'forward', 'dist': 1.0}),
    ('เดินหน้าหนึ่งเมตร', {'action': 'move', 'dir': 'forward', 'dist': 1.0}),
    ('เดิน หน้า สอง เมตร ครับ', {'action': 'move', 'dir': 'forward', 'dist': 2.0}),
    ('เดินหน้าสามสิบเซน', {'action': 'move', 'dir': 'forward', 'dist': 0.3}),
    ('ถอยหลัง', {'action': 'move', 'dir': 'backward', 'dist': 0.5}),
    ('ถอยหลังครึ่งเมตร', {'action': 'move', 'dir': 'backward', 'dist': 0.5}),
    ('ถอยหลังหนึ่งเมตรครึ่ง', {'action': 'move', 'dir': 'backward', 'dist': 1.5}),
    ('ถอยหลัง ศูนย์จุดแปด เมตร', {'action': 'move', 'dir': 'backward', 'dist': 0.8}),
    ('เดินหน้า ๒ เมตร', {'action': 'move', 'dir': 'forward', 'dist': 2.0}),
    ('move forward 2 meters', {'action': 'move', 'dir': 'forward', 'dist': 2.0}),
    ('เดินหน้าช้าๆ 1 เมตร', {'action': 'move', 'dir': 'forward', 'dist': 1.0, 'speed': 0.1}),
    ('เดินหน้า 1 เมตร ความเร็ว 0.25', {'action': 'move', 'dir': 'forward', 'dist': 1.0, 'speed': 0.25}),
    # สไลด์ / ซ้าย / ขวา
    ('สไลด์ซ้าย', {'action': 'strafe', 'dir': 'left', 'dist': 0.5}),
    ('สไลด์ขวาหนึ่งเมตร', {'action': 'strafe', 'dir': 'right', 'dist': 1.0}),
    ('เลื่อนไปทางซ้าย 50 ซม.', {'action': 'strafe', 'dir': 'left', 'dist': 0.5}),
    ('ไปทางขวาสองเมตร', {'action': 'strafe', 'dir': 'right', 'dist': 2.0}),
    ('ซ้าย', {'action': 'strafe', 'dir': 'left'}),
    ('ขวา 1 เมตร', {'action': 'strafe', 'dir': 'right', 'dist': 1.0}),
    ('สลายซ้ายห้าสิบเซนติเมตร', {'action': 'strafe', 'dir': 'left', 'dist': 0.5}),  # ผล ASR จริง
    # คำปฏิเสธการหมุน + "นิดนึง" (เจอตอนทดสอบจริง)
    ('เคลื่อนไปทางซ้ายแบบไม่ต้องหันตัว เจ็ดสิบเซน', {'action': 'strafe', 'dir': 'left', 'dist': 0.7}),
    ('สไลด์ขวาโดยไม่หมุน', {'action': 'strafe', 'dir': 'right'}),
    ('ขยับไปข้างหน้าอีกนิด', {'action': 'move', 'dir': 'forward', 'dist': 0.2}),
    ('หมุนซ้ายนิดนึง', {'action': 'rotate', 'dir': 'left', 'angle': 30.0}),
    # เฉียง
    ('เฉียงขวาไปข้างหน้า 0.5 เมตร', {'action': 'diagonal', 'dir': 'forward_right', 'dist': 0.5}),
    ('วิ่งเฉียงซ้าย', {'action': 'diagonal', 'dir': 'forward_left'}),
    ('ถอยหลังเฉียงซ้าย 1 เมตร', {'action': 'diagonal', 'dir': 'backward_left', 'dist': 1.0}),
    ('ทแยงหลังขวา', {'action': 'diagonal', 'dir': 'backward_right'}),
    # หมุน
    ('หมุน 90 องศา', {'action': 'rotate', 'dir': 'left', 'angle': 90.0}),
    ('หมุนขวาเก้าสิบองศา', {'action': 'rotate', 'dir': 'right', 'angle': 90.0}),
    ('หมุนซ้ายหนึ่งร้อยแปดสิบองศา', {'action': 'rotate', 'dir': 'left', 'angle': 180.0}),
    ('เลี้ยวขวา', {'action': 'rotate', 'dir': 'right', 'angle': 90.0}),
    ('หันหลัง', {'action': 'rotate', 'angle': 180.0}),
    ('หมุนรอบตัว', {'action': 'rotate', 'angle': 360.0}),
    ('หมุนรอบตัวสองรอบ', {'action': 'rotate', 'angle': 720.0}),
    ('หมุนตามเข็มนาฬิกา 45 องศา', {'action': 'rotate', 'dir': 'right', 'angle': 45.0}),
    ('หมุนซ้ายช้าๆ', {'action': 'rotate', 'dir': 'left', 'speed': 0.4}),
    # เต้น / ส่าย
    ('เต้นหน่อย', {'action': 'dance', 'name': 'dance'}),
    ('ส่ายไปมา', {'action': 'dance', 'name': 'shake'}),
    ('เต้นท่าสี่เหลี่ยม', {'action': 'dance', 'name': 'square'}),
    ('เต้นวงกลม', {'action': 'dance', 'name': 'circle'}),
]

# ประโยคที่ไม่ควร match (ต้องส่งต่อ LLM) — สำคัญเพื่อไม่ให้หุ่นขยับผิด
NO_MATCH = [
    'สวัสดีครับ',
    'วันนี้อากาศดีไหม',
    'หลังจากนั้นค่อยว่ากัน',
    'มือซ้ายของฉันเจ็บ',
    'ช่วยเปิดไฟหน่อย',
    '',
    'สไลด์ไปหน่อย',   # ไม่บอกซ้าย/ขวา
]


@pytest.mark.parametrize('text,expected', CASES)
def test_parse(text, expected):
    result = p(text)
    assert result is not None, f'ไม่ match: {text}'
    for key, value in expected.items():
        if isinstance(value, float):
            assert result.get(key) == pytest.approx(value), f'{text}: {result}'
        else:
            assert result.get(key) == value, f'{text}: {result}'


@pytest.mark.parametrize('text', NO_MATCH)
def test_no_match(text):
    assert p(text) is None


def test_enough_sentences():
    assert len(CASES) >= 20


@pytest.mark.parametrize('text,expected', [
    ('หนึ่ง', '1'),
    ('สิบ', '10'),
    ('สิบเอ็ด', '11'),
    ('ยี่สิบห้า', '25'),
    ('เก้าสิบ', '90'),
    ('หนึ่งร้อยแปดสิบ', '180'),
    ('สามร้อยหกสิบ', '360'),
    ('ศูนย์จุดห้า', '0.5'),
    ('๔๕', '45'),
    ('ครึ่งเมตร', '0.5เมตร'),
    ('2เมตรครึ่ง', '2.5เมตร'),
])
def test_thai_numbers(text, expected):
    assert convert_thai_numbers(text) == expected


@pytest.mark.parametrize('num,expected', [
    ('0', 'ศูนย์'), ('1', 'หนึ่ง'), ('10', 'สิบ'), ('11', 'สิบเอ็ด'), ('21', 'ยี่สิบเอ็ด'),
    ('90', 'เก้าสิบ'), ('101', 'หนึ่งร้อยเอ็ด'), ('180', 'หนึ่งร้อยแปดสิบ'), ('360', 'สามร้อยหกสิบ'),
    ('0.5', 'ศูนย์จุดห้า'), ('1.25', 'หนึ่งจุดสองห้า'), ('-90', 'ลบเก้าสิบ'),
])
def test_number_to_thai(num, expected):
    from voice_control.thai_numbers import number_to_thai
    assert number_to_thai(num) == expected


def test_spell_roundtrip():
    from voice_control.thai_numbers import spell_numbers_thai
    s = spell_numbers_thai('หมุนขวา 90 องศา เดินหน้า 0.5 เมตร')
    assert s == 'หมุนขวา เก้าสิบ องศา เดินหน้า ศูนย์จุดห้า เมตร'
    # อ่านกลับด้วย parser ต้องได้เลขเดิม
    assert convert_thai_numbers(s.replace(' ', '')) == 'หมุนขวา90องศาเดินหน้า0.5เมตร'


@pytest.mark.parametrize('text,expected', [
    ('หมุนขวาเก้าสิบองศา', ['หมุนขวาเก้าสิบองศา']),
    ('ช่วยเดินหน้า 1 เมตรหน่อย', ['เดินหน้า1เมตร']),
    ('สไลด์ซ้ายช้าๆ', ['สไลด์ซ้ายช้า']),   # คำติดกันรวมเป็นช่วงเดียว
    ('เต้นหน่อย', ['เต้น']),
    ('สวัสดีครับ', []),
])
def test_find_keywords(text, expected):
    from voice_control.keyword_parser import find_keywords
    assert find_keywords(text, DANCES) == expected


def test_intent_label():
    from voice_control.intent_schema import intent_label
    assert intent_label({'action': 'rotate', 'dir': 'right', 'angle': 90.0}) == 'หมุนขวา 90°'
    assert intent_label({'action': 'strafe', 'dir': 'left', 'dist': 0.5}) == 'สไลด์ซ้าย 0.5 ม.'
    assert intent_label({'action': 'dance', 'name': 'circle'}, {'circle': 'วงกลม'}) == 'เต้น · วงกลม'
    assert intent_label(None) == 'ไม่เข้าใจ'


@pytest.mark.parametrize('text,expected', [
    ('เดินตามฉันหน่อย', {'action': 'follow', 'target': 'person'}),
    ('ตามผมมา', {'action': 'follow', 'target': 'person'}),
    ('follow me', {'action': 'follow', 'target': 'person'}),
    ('ตามแมวไป', {'action': 'follow', 'target': 'cat'}),
    ('ตามหาขวดน้ำ', {'action': 'find', 'target': 'bottle'}),
    ('ช่วยหาแก้วกาแฟให้หน่อย', {'action': 'find', 'target': 'cup'}),
    ('ไปหาเก้าอี้', {'action': 'find', 'target': 'chair'}),
    ('หาโทรศัพท์', {'action': 'find', 'target': 'cell phone'}),
    ('ค้นหาคน', {'action': 'find', 'target': 'person'}),
    ('หมุนตามเข็มนาฬิกา 45 องศา', {'action': 'rotate', 'dir': 'right'}),   # "ตามเข็ม" ไม่ใช่เดินตาม
    ('หยุดตาม', {'action': 'stop'}),
])
def test_follow_find(text, expected):
    r = p(text)
    assert r is not None and all(r.get(k) == v for k, v in expected.items()), f'{text}: {r}'


@pytest.mark.parametrize('text', ['หาจนเจอ', 'ตามหาประแจ', 'เป้าหมายของเรา'])
def test_follow_find_no_match(text):
    assert p(text) is None


def test_validate_targets():
    from voice_control.intent_schema import IntentError, validate_intent
    assert validate_intent({'action': 'find', 'target': 'ขวดน้ำ'})['target'] == 'bottle'
    assert validate_intent({'action': 'follow'})['target'] == 'person'
    with pytest.raises(IntentError):
        validate_intent({'action': 'find', 'target': 'wrench'})
