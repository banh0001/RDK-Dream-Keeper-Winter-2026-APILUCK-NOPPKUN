# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""ตามหาแบบไม่บอกชื่อ ("ตามหาอันนี้" / "ช่วยหาหน่อย"), เลือกของที่ยกให้กล้องดู, ทิศที่โล่งสำหรับย้ายจุดหา, คำตอบสำเร็จรูป"""
import math
import os
import random
import time

import pytest

from voice_control.follow_control import open_headings, pick_shown_object
from voice_control.keyword_parser import parse_command, parse_find_request
from voice_control.robot_faq import RobotFAQ, date_text, time_text

FAQ_FILE = os.path.join(os.path.dirname(__file__), '..', 'config', 'faq.yaml')


@pytest.mark.parametrize('text,want', [
    ('ไปตามหาวัตถุนี้ให้หน่อย', 'this'),
    ('ลูลู่ ไปตามหาอันนี้หน่อยครับ', 'this'),
    ('ช่วยหาสิ่งนี้ที', 'this'),
    ('หาของชิ้นนี้ให้หน่อย', 'this'),
    ('ไปหาตัวนี้', 'this'),
    ('ตามหาวัตถุนี้ได้ไหมครับ', 'this'),
    ('find this', 'this'),
    ('ไปตามหาของให้หน่อย', 'ask'),
    ('ช่วยหาของให้หน่อยได้ไหม', 'ask'),
    ('ตามหา', 'ask'),
    # ไม่ใช่: บอกชื่อของแล้ว / เป็นคำถาม / หาคน-สิ่งที่ไม่รู้จัก / หยุด
    ('ตามหาขวดน้ำ', None),
    ('ตามหาคนนี้', None),
    ('หาอะไรกินดี', None),
    ('หาเงินยังไง', None),
    ('ไปหาบรูซ', None),
    ('อันนี้คืออะไร', None),
    ('หยุดตามหา', None),
    ('เดินหน้า 1 เมตร', None),
])
def test_find_request(text, want):
    assert parse_find_request(text) == want


def test_named_find_still_parsed_normally():
    assert parse_command('ไปตามหาขวดน้ำให้หน่อย') == {'action': 'find', 'target': 'bottle'}
    assert parse_command('ตามหาคนนี้')['target'] == 'person'


def _det(*items, w=640, h=480):
    return {'w': w, 'h': h, 'dets': [{'name': n, 'conf': c, 'box': b} for n, c, b in items]}


def test_pick_shown_object_prefers_held_object_over_person_and_furniture():
    det = _det(('person', 0.9, [100, 0, 540, 480]),             # คนที่ยกของ (ใหญ่สุด แต่ไม่นับ)
               ('dining table', 0.8, [0, 300, 640, 480]),       # โต๊ะเต็มขอบล่าง
               ('bottle', 0.7, [280, 150, 360, 330]))           # ขวดกลางภาพ
    assert pick_shown_object(det)['name'] == 'bottle'


def test_pick_shown_object_center_beats_edge():
    det = _det(('cup', 0.8, [0, 200, 90, 290]), ('book', 0.8, [280, 200, 370, 290]))
    assert pick_shown_object(det)['name'] == 'book'


def test_pick_shown_object_none():
    assert pick_shown_object(None) is None
    assert pick_shown_object(_det(('person', 0.9, [0, 0, 100, 100]))) is None
    assert pick_shown_object(_det(('cup', 0.2, [0, 0, 100, 100]))) is None
    # มีแต่เฟอร์นิเจอร์ -> ยังเลือกได้ (อาจตั้งใจให้หาเก้าอี้จริงๆ)
    assert pick_shown_object(_det(('chair', 0.8, [200, 100, 400, 400])))['name'] == 'chair'


def _corridor_scan(n=360):
    """ทางเดินแคบตามแกน x: ข้างหน้า (0°) โล่ง 5 m, ข้างหลัง 1 m, ซ้าย/ขวา 0.6 m"""
    ranges = []
    for i in range(n):
        a = -math.pi + i * 2 * math.pi / n
        c, s = math.cos(a), math.sin(a)
        cands = []
        if c > 1e-6:
            cands.append(5.0 / c)
        if c < -1e-6:
            cands.append(-1.0 / c)
        if abs(s) > 1e-6:
            cands.append(0.6 / abs(s))
        ranges.append(min(cands))
    return {'angle_min': -math.pi, 'angle_increment': 2 * math.pi / n, 'range_min': 0.05, 'range_max': 12.0,
            'ranges': ranges}


def test_open_headings_picks_long_corridor():
    heads = open_headings(_corridor_scan())
    h, clear = heads[0]
    assert abs(h) < math.radians(1) and clear > 1.5


def test_open_headings_excludes_back():
    heads = open_headings(_corridor_scan(), max_back_deg=135.0)
    assert all(abs(h) <= math.radians(135) + 1e-9 for h, _ in heads)
    assert open_headings(None) == []


def test_open_headings_respects_lidar_yaw():
    # ไลดาร์ติดหันหลัง (pi): ทางโล่งในเฟรมไลดาร์ = 0° -> ในเฟรมหุ่นต้องเป็น ±180°
    h, _ = open_headings(_corridor_scan(), lidar_yaw=math.pi)[0]
    assert abs(abs(h) - math.pi) < math.radians(1)


@pytest.fixture
def faq():
    return RobotFAQ.load(FAQ_FILE, name='ลูลู่', creator='บรูซ')


@pytest.mark.parametrize('q,want', [
    ('ลูลู่ชื่ออะไร', 'identity'),
    ('เธอคือใคร', 'identity'),
    ('ใครสร้างเธอ', 'creator'),
    ('ใครเป็นคนสร้างลูลู่', 'creator'),
    ('บรูซคือใคร', 'creator_info'),
    ('บรูสเป็นใคร', 'creator_info'),       # ASR สะกดผิด
    ('รู้จักบรูซไหม', 'creator_info'),
    ('ลูลู่ทำอะไรได้บ้าง', 'abilities'),
    ('สั่งอะไรได้บ้าง', 'how_to_use'),
    ('หุ่นยนต์ลูลู่ทำงานยังไงครับ', 'how_it_works'),
    ('หลักการทำงานของลูลู่', 'how_it_works'),
    ('ใช้บอร์ดอะไร', 'how_it_works'),
    ('ล้อแมคคานัมทำงานยังไง', 'mecanum'),
    ('สไลด์ได้ยังไง', 'mecanum'),
    ('มองเห็นยังไง', 'vision'),
    ('ได้ยินผมยังไง', 'hearing'),
    ('แผนที่ทำงานยังไง', 'mapping'),
    ('ตามหาได้ยังไง', 'find_how'),
    ('กี่โมงแล้ว', 'time'),
    ('วันนี้วันอะไร', 'date'),
])
def test_faq_matches(faq, q, want):
    m = faq.match(q, ai_available=True)
    assert m and m[0] == want


@pytest.mark.parametrize('q', ['ช่วยเล่านิทานให้ฟังหน่อย', 'ทำไมท้องฟ้าสีฟ้า', 'กินข้าวยัง',
                               'ผมทำงานหนักมากเลยวันนี้ทำยังไงดี', 'เดินหน้า', 'สวัสดี', 'ขอบคุณนะ'])
def test_faq_leaves_open_chat_to_ai(faq, q):
    assert faq.match(q, ai_available=True) is None


def test_faq_small_talk_when_ai_offline(faq):
    assert faq.match('สวัสดี', ai_available=False)[0] == 'greet'
    assert faq.match('ขอบคุณนะ', ai_available=False)[0] == 'thanks'


def test_faq_answers_are_speakable(faq):
    faq.rng = random.Random(1)
    for e in faq.entries:
        for a in e['answers']:
            text = a.replace('{name}', 'ลูลู่').replace('{creator}', 'บรูซ')
            assert '{' not in text and '*' not in text and 'http' not in text
            assert text.endswith('ครับ'), e['id']
    assert 'บรูซ' in faq.answer('ใครสร้างเธอ')


def test_time_date_text():
    t = time.mktime((2026, 12, 3, 15, 5, 0, 0, 0, -1))
    assert time_text(t) == 'ตอนนี้ 15 นาฬิกา 5 นาทีครับ'
    assert date_text(t) == 'วันนี้วันพฤหัสบดีที่ 3 ธันวาคม 2569 ครับ' or 'ธันวาคม 2569' in date_text(t)


def test_long_sentence_goes_to_ai(faq):
    assert faq.match('ช่วยอธิบายหน่อยว่าใครสร้างเธอ แล้วทำไมถึงตั้งชื่อนี้ แล้วตอนสร้างยากไหม เล่าให้ฟังละเอียดๆ') is None
