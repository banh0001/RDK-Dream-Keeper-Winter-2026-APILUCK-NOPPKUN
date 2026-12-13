# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""หลายภาษา: อังกฤษ/จีน -> ประโยคไทยมาตรฐาน -> parser เดิม, และแปลคำตอบกลับ"""
import pytest

from voice_control import nav_voice
from voice_control.i18n import has_thai, reply, to_thai, tts_lang, zh_number
from voice_control.intent_schema import describe_intent
from voice_control.keyword_parser import parse_command

NAV = {'mode': 'navigation', 'stack': 'ready', 'maps': ['home'],
       'waypoints': {'kitchen': {}, 'living room': {}, '厨房': {}}, 'robot': [0, 0, 0]}


def kw(text, lang):
    return parse_command(to_thai(text, lang), {'เต้น': 'default'}, {})


@pytest.mark.parametrize('text,lang,want', [
    ('Stop!', 'en', {'action': 'stop'}),
    ('please stop now', 'en', {'action': 'stop'}),
    ('Cancel.', 'en', {'action': 'stop'}),
    ('停', 'zh', {'action': 'stop'}),
    ('停下来！', 'zh', {'action': 'stop'}),
    ('不要动', 'zh', {'action': 'stop'}),
    ('取消', 'zh', {'action': 'stop'}),
    ('Move forward 1 meter.', 'en', {'action': 'move', 'dir': 'forward', 'dist': 1.0}),
    ('go forward', 'en', {'action': 'move', 'dir': 'forward', 'dist': 0.5}),
    ('Go back 50 cm', 'en', {'action': 'move', 'dir': 'backward', 'dist': 0.5}),
    ('move backward two meters', 'en', {'action': 'move', 'dir': 'backward', 'dist': 2.0}),
    ('Slide left', 'en', {'action': 'strafe', 'dir': 'left', 'dist': 0.5}),
    ('move right 1.5 m', 'en', {'action': 'strafe', 'dir': 'right', 'dist': 1.5}),
    ('Turn left.', 'en', {'action': 'rotate', 'dir': 'left', 'angle': 90.0}),
    ('turn right 45 degrees', 'en', {'action': 'rotate', 'dir': 'right', 'angle': 45.0}),
    ('Turn around', 'en', {'action': 'rotate', 'dir': 'left', 'angle': 360.0}),
    ('move forward left', 'en', {'action': 'diagonal', 'dir': 'forward_left', 'dist': 0.5}),
    ('Follow me', 'en', {'action': 'follow', 'target': 'person'}),
    ('Find the bottle', 'en', {'action': 'find', 'target': 'bottle'}),
    ('look for my phone', 'en', {'action': 'find', 'target': 'cell phone'}),
    ('Where is the cup?', 'en', {'action': 'find', 'target': 'cup'}),
    ('前进', 'zh', {'action': 'move', 'dir': 'forward', 'dist': 0.5}),
    ('向前走一米', 'zh', {'action': 'move', 'dir': 'forward', 'dist': 1.0}),
    ('後退兩米', 'zh', {'action': 'move', 'dir': 'backward', 'dist': 2.0}),
    ('后退五十厘米', 'zh', {'action': 'move', 'dir': 'backward', 'dist': 0.5}),
    ('向左移动', 'zh', {'action': 'strafe', 'dir': 'left', 'dist': 0.5}),
    ('右移一点五米', 'zh', {'action': 'strafe', 'dir': 'right', 'dist': 1.5}),
    ('左转', 'zh', {'action': 'rotate', 'dir': 'left', 'angle': 90.0}),
    ('向右转四十五度', 'zh', {'action': 'rotate', 'dir': 'right', 'angle': 45.0}),
    ('转一圈', 'zh', {'action': 'rotate', 'dir': 'left', 'angle': 360.0}),
    ('跟着我', 'zh', {'action': 'follow', 'target': 'person'}),
    ('找瓶子', 'zh', {'action': 'find', 'target': 'bottle'}),
    ('帮我找一下手机', 'zh', {'action': 'find', 'target': 'cell phone'}),
    ('杯子在哪里？', 'zh', {'action': 'find', 'target': 'cup'}),
])
def test_motion_commands_reach_thai_parser(text, lang, want):
    assert kw(text, lang) == want


@pytest.mark.parametrize('text,lang,op,name', [
    ('Start mapping', 'en', 'mode', None),
    ('create a new map', 'en', 'mode', None),
    ('开始建图', 'zh', 'mode', None),
    ('建一张地图', 'zh', 'mode', None),
    ('This is the bedroom', 'en', 'save_waypoint', 'bedroom'),
    ('Mark this spot as dining area', 'en', 'save_waypoint', 'dining area'),
    ('remember this place as garage', 'en', 'save_waypoint', 'garage'),
    ('这里是卧室', 'zh', 'save_waypoint', '卧室'),
    ('把这里记为客厅', 'zh', 'save_waypoint', '客厅'),
    ('Go to the kitchen', 'en', 'goto', 'kitchen'),
    ('take me to living room', 'en', 'goto', 'living room'),
    ('navigate to Kitchen.', 'en', 'goto', 'kitchen'),
    ('去厨房', 'zh', 'goto', '厨房'),
    ('带我去厨房吧', 'zh', 'goto', '厨房'),
])
def test_nav_commands(text, lang, op, name):
    nav = dict(NAV, mode='mapping') if op == 'mode' else NAV
    if op == 'mode':
        nav = dict(NAV, mode='idle', stack='off')
    th = to_thai(text, lang)
    a = nav_voice.decide(th, nav, parse_command(th, {}, {}))
    assert a is not None and a.cmd is not None, (text, th, a)
    assert a.cmd['op'] == op and a.cmd.get('name') == name


def test_save_map_and_list_and_confirm():
    nav = dict(NAV, mode='mapping')
    for text, lang in (('Save the map as office', 'en'), ('保存地图为办公室', 'zh')):
        th = to_thai(text, lang)
        a = nav_voice.decide(th, nav, None)
        assert a.cmd['op'] == 'save_map', th
    for text, lang in (('What places do you know?', 'en'), ('有哪些地方', 'zh'), ('Where can you go?', 'en')):
        a = nav_voice.decide(to_thai(text, lang), NAV, None)
        assert a and a.cmd is None and 'kitchen' in a.say, text
    a = nav_voice.decide(to_thai('this is kitchen', 'en'), NAV, None)       # ชื่อซ้ำ -> ถาม
    assert a.pending
    for yes, lang in (('Yes', 'en'), ('yeah sure', 'en'), ('是的', 'zh'), ('好', 'zh')):
        assert nav_voice.resolve_pending(to_thai(yes, lang), a.pending, NAV).cmd['op'] == 'save_waypoint', yes
    for no, lang in (('No', 'en'), ('不要', 'zh')):
        assert nav_voice.resolve_pending(to_thai(no, lang), a.pending, NAV).cmd is None, no


def test_unknown_is_chat():
    for text, lang in (('How are you today?', 'en'), ('What is your name', 'en'), ('你好', 'zh'), ('今天天气怎么样', 'zh')):
        assert to_thai(text, lang) is None, text


def test_thai_passthrough():
    assert to_thai('ไปหาโต๊ะ', 'en') == 'ไปหาโต๊ะ'           # พิมพ์ไทยตอนเลือกอังกฤษก็ยังได้
    assert to_thai('Stop', 'th') == 'Stop'


@pytest.mark.parametrize('s,v', [('一', 1), ('两', 2), ('十', 10), ('十五', 15), ('九十', 90), ('一百八十', 180),
                                 ('零点五', 0.5), ('一点五', 1.5), ('半', 0.5), ('2', 2)])
def test_zh_number(s, v):
    assert zh_number(s) == v


# ------------------------------------------------------------------ คำตอบ
REPLY_SAMPLES = [describe_intent(i) for i in (
    {'action': 'stop'}, {'action': 'follow', 'target': 'person'}, {'action': 'follow', 'target': 'dog'},
    {'action': 'find', 'target': 'bottle'}, {'action': 'move', 'dir': 'forward', 'dist': 1.0},
    {'action': 'move', 'dir': 'backward', 'dist': 0.5}, {'action': 'strafe', 'dir': 'left', 'dist': 0.5},
    {'action': 'diagonal', 'dir': 'forward_right', 'dist': 0.5}, {'action': 'rotate', 'dir': 'right', 'angle': 90},
    {'action': 'dance', 'name': 'x'})] + [
    'ไม่เข้าใจคำสั่ง', 'ถึงkitchenแล้วครับ', 'ถึงเป้าหมายแล้วครับ', 'ไปไม่ถึงครับ', 'บันทึกแผนที่ office แล้วครับ',
    'ขอโทษครับ no such waypoint', 'เจอแล้วครับ', 'เจอขวดแล้วครับ ห่างประมาณ 1.2 เมตร', 'เจอขวดแล้ว อยู่ตรงหน้าครับ',
    'หาแก้วไม่เจอครับ', 'มองไม่เห็นแก้วเลยครับ', 'แถวนี้ไม่เห็นแก้วครับ ขอเดินไปดูอีกทางนะครับ',
    'ไม่เห็นคุณแล้วครับ กำลังมองหา', 'หาไม่เจอครับ หยุดเดินตามแล้ว', 'ผมจำได้ว่าเห็นขวดอยู่แถวนั้น กำลังเดินไปครับ',
]


def _nav_says():
    out = []
    navs = [NAV, dict(NAV, mode='mapping'), dict(NAV, mode='idle', stack='off', waypoints={}),
            dict(NAV, stack='starting'), dict(NAV, robot=None), {}]
    texts = ['สร้างแผนที่', 'บันทึกแผนที่ชื่อhome', 'บันทึกแผนที่ชื่อoffice', 'บันทึกแผนที่', 'ตรงนี้คือkitchen',
             'ตรงนี้คือgarage', 'มีจุดอะไรบ้าง', 'ไปที่kitchen', 'ไปที่bathroom', 'ไปkitch', 'ไปที่living']
    for nav in navs:
        for t in texts:
            a = nav_voice.decide(t, nav, None)
            if a:
                out.append(a.say)
                if a.pending:
                    for ans in ('ใช่', 'ไม่'):
                        r = nav_voice.resolve_pending(ans, a.pending, nav)
                        if r != 'drop':
                            out.append(r.say)
    return out


@pytest.mark.parametrize('lang', ['en', 'zh'])
def test_every_system_reply_is_translated(lang):
    for th in REPLY_SAMPLES + _nav_says():
        out = reply(th, lang)
        assert not has_thai(out), f'{lang}: ยังไม่มีคำแปลของ "{th}" -> "{out}"'


def test_reply_examples():
    assert reply('กำลังไปkitchenครับ', 'en') == 'Going to kitchen.'
    assert reply('กำลังไป厨房ครับ', 'zh') == '正在去厨房。'
    assert reply('กำลังหาขวดครับ', 'en') == 'Looking for the bottle.'
    assert reply('กำลังหาขวดครับ', 'zh') == '正在找瓶子。'
    assert reply('หยุดแล้วครับ', 'th') == 'หยุดแล้วครับ'
    assert reply('Hello there', 'zh') == 'Hello there'            # คำตอบ AI ที่เป็นภาษานั้นอยู่แล้ว


def test_tts_lang():
    assert tts_lang('หยุดแล้วครับ') == 'th' and tts_lang('已停止。') == 'zh-CN' and tts_lang('Stopped.') == 'en'
