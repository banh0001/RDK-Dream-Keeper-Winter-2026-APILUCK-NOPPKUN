# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""robot_senses + tool ใหม่ของ chat agent (look_around, where_is, express, profile)"""
import json

from voice_control.robot_senses import PersonGreeter, describe_view, greeting_text, where_is
from voice_control.typhoon_agent import TyphoonAgent

from test_chat_agent import FakeRobot
from test_typhoon_agent import FakeSession, Resp, call_chunks, sse, text_chunks


def det(*items, w=640, h=480):
    return {'w': w, 'h': h, 'dets': [{'name': n, 'conf': c, 'box': list(b)} for n, c, b in items]}


def test_describe_view_groups_and_sides():
    v = describe_view(det(('person', 0.9, (10, 50, 150, 450)), ('person', 0.8, (500, 200, 600, 330)),
                          ('bottle', 0.7, (300, 300, 340, 380)), ('cup', 0.2, (0, 0, 10, 10))))
    assert v['เห็น'][0].startswith('คน 2 คน') and 'ทางซ้าย ใกล้มาก' in v['เห็น'][0] and 'ทางขวา ไกลหน่อย' in v['เห็น'][0]
    assert any(s.startswith('ขวด') and 'ตรงหน้า' in s for s in v['เห็น'])
    assert not any('ถ้วย' in s for s in v['เห็น'])          # conf ต่ำ -> ตัดทิ้ง
    assert 'ไม่เห็น' in describe_view(det())['เห็น']
    assert 'กล้อง' in describe_view(None)


def test_where_is_direction_distance_and_unknown():
    objs = [{'cls': 'bottle', 'th': 'ขวด', 'x': 2.0, 'y': 0.0, 'hits': 5, 'last': 1000.0},
            {'cls': 'chair', 'th': 'เก้าอี้', 'x': 0.0, 'y': -1.0, 'hits': 3, 'last': 400.0}]
    r = where_is(objs, 'bottle', robot=[0.0, 0.0, 0.0], now=1030.0)['ผล'][0]
    assert r['ทิศ'] == 'ข้างหน้า' and r['ห่างจากหุ่น'] == '2.0 เมตร' and r['เห็นล่าสุด'] == 'เมื่อกี้'
    r = where_is(objs, 'เก้าอี้', robot=[0.0, 0.0, 0.0], now=1000.0)['ผล'][0]
    assert r['ทิศ'] == 'ด้านขวา' and r['เห็นล่าสุด'] == 'ประมาณ 10 นาทีก่อน'
    miss = where_is(objs, 'laptop')
    assert 'ไม่เคยเห็น' in miss['ผล'] and 'ขวด' in miss['ของที่จำได้']


def test_greeter_once_per_visit_and_respects_busy_and_talk():
    g = PersonGreeter(frames=3, window=4, cooldown=10, absent_reset=5, quiet_after_talk=3)
    near, empty = det(('person', 0.9, (100, 100, 300, 460))), det()
    far = det(('person', 0.9, (100, 100, 150, 180)))
    assert [g.update(far, now=t) for t in range(5)] == [False] * 5          # ไกล -> ไม่ทัก
    assert [g.update(near, now=10 + t) for t in range(4)] == [False, False, True, False]
    assert not any(g.update(near, now=20 + t) for t in range(10))          # ยืนอยู่ต่อ -> ไม่ทักซ้ำ
    for t in range(7):
        g.update(empty, now=40 + t)                                          # เดินออกไป -> armed ใหม่
    assert g.update(near, busy=True, now=50) is False and g.update(near, busy=True, now=51) is False
    g.note_talk(now=51.5)
    assert g.update(near, now=52) is False                                   # เพิ่งคุย -> รอ
    assert g.update(near, now=55) is True


def test_greeting_text_time_of_day():
    class R:
        @staticmethod
        def choice(xs):
            return xs[0]
    assert greeting_text(hour=8, rng=R) == 'สวัสดีตอนเช้าครับ'
    assert greeting_text(hour=13, rng=R) == 'สวัสดีครับ'


class SenseRobot(FakeRobot):
    def look(self):
        return {'เห็น': ['คน 1 คน: ตรงหน้า ใกล้']}

    def where_is(self, target):
        return {'ผล': [{'ชื่อ': target}]}


def typhoon(responses, dances=('dance', 'gesture_hello', 'gesture_happy'), **kw):
    robot, s = SenseRobot(), FakeSession(responses)
    a = TyphoonAgent(robot, list(dances), {'gesture_hello': 'ท่าทักทาย'}, api_key='k', session=s, **kw)
    return a, robot, s


def test_tools_profile_and_gesture_enum():
    a, _, s = typhoon([Resp(200, sse(*text_chunks('ผมชื่อลูลู่ครับ')))], profile='- สร้างโดยทีมทดสอบ')
    a.ask('เธอเป็นใคร')
    body = s.calls[0]
    assert 'สร้างโดยทีมทดสอบ' in body['messages'][0]['content']
    tools = {t['function']['name']: t['function'] for t in body['tools']}
    assert {'look_around', 'where_is', 'express'} <= set(tools)
    assert tools['express']['parameters']['properties']['emotion']['enum'] == ['happy', 'hello']
    assert 'gesture_hello' not in tools['dance']['parameters']['properties']['name']['enum']


def test_look_around_returns_view_to_model():
    a, _, s = typhoon([Resp(200, sse(*call_chunks('c1', 'look_around', {}))),
                       Resp(200, sse(*text_chunks('เห็นคนหนึ่งคนอยู่ตรงหน้าครับ')))])
    assert a.ask('เห็นอะไรบ้าง')[0] == 'เห็นคนหนึ่งคนอยู่ตรงหน้าครับ'
    tool_msg = s.calls[1]['messages'][-1]
    assert tool_msg['role'] == 'tool' and 'ตรงหน้า' in json.loads(tool_msg['content'])['เห็น'][0]


def test_where_is_and_express():
    a, robot, s = typhoon([Resp(200, sse(*call_chunks('c1', 'where_is', {'target': 'bottle'}))),
                           Resp(200, sse(*call_chunks('c2', 'express', {'emotion': 'hello'}, text='สวัสดีครับ')))])
    reply, intents = a.ask('ขวดน้ำอยู่ไหน')
    assert 'bottle' in s.calls[1]['messages'][-1]['content']
    assert reply == 'สวัสดีครับ' and intents == [{'action': 'dance', 'name': 'gesture_hello'}]
    assert robot.intents[-1]['name'] == 'gesture_hello'


def test_express_without_gestures_is_not_offered():
    a, _, s = typhoon([Resp(200, sse(*text_chunks('ครับ')))], dances=('dance',))
    a.ask('หวัดดี')
    assert 'express' not in {t['function']['name'] for t in s.calls[0]['tools']}


def test_fake_express_text_is_removed_and_performed():
    from voice_control.typhoon_agent import split_fake_express
    assert split_fake_express('สวัสดีค่ะ ลูลู่อยู่นี่ครับ\n(express happy)') == ('สวัสดีครับ ลูลู่อยู่นี่ครับ', ['happy'])
    assert split_fake_express('ได้คะแนนดีครับ') == ('ได้คะแนนดีครับ', [])
    a, robot, s = typhoon([Resp(200, sse(*text_chunks('ขอบคุณค่ะ (express happy)')))])
    reply, intents = a.ask('เก่งมาก')
    assert reply == 'ขอบคุณครับ' and intents == [{'action': 'dance', 'name': 'gesture_happy'}]
    assert robot.intents[-1]['name'] == 'gesture_happy'


def test_gesture_without_words_gets_natural_reply():
    a, _, _ = typhoon([Resp(200, sse(*call_chunks('c1', 'express', {'emotion': 'happy'})))])
    assert a.ask('เก่งมาก')[0] == 'ขอบคุณครับ'


def test_describe_view_uses_distance_when_available():
    d = det(('person', 0.9, (10, 50, 150, 450)), ('bottle', 0.8, (300, 200, 330, 260)))
    d['dets'][0].update(dist=1.84, dist_src='lidar')
    d['dets'][1].update(dist=0.62, dist_src='lidar')
    v = describe_view(d)
    assert any('ห่าง 1.8 เมตร' in x for x in v['เห็น'])
    assert any('ห่าง 62 เซนติเมตร' in x for x in v['เห็น'])
    d['dets'][0].update(dist=2.5, dist_src='size')
    assert any('ห่างประมาณ 2.5 เมตร' in x for x in describe_view(d)['เห็น'])
