# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""chat_agent: ลำดับ history, การเรียก tool, คำสั่งที่ไม่ต้องเรียก API รอบสอง (ใช้ client ปลอม ไม่ต่อเน็ต)"""
import copy
from types import SimpleNamespace as NS

import pytest

from voice_control.chat_agent import ChatAgent, ChatError, RobotPort


def text(t):
    return NS(type='text', text=t)


def tool(id_, name, inp):
    return NS(type='tool_use', id=id_, name=name, input=inp)


def msg(*blocks, stop=None):
    stop = stop or ('tool_use' if any(b.type == 'tool_use' for b in blocks) else 'end_turn')
    return NS(content=list(blocks), stop_reason=stop)


class FakeStream:
    def __init__(self, m):
        self.m = m

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        for b in self.m.content:
            if b.type == 'text':
                yield NS(type='text', text=b.text)

    def get_final_message(self):
        return self.m


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.beta = NS(messages=NS(stream=self._stream))

    def _stream(self, **kw):
        self.calls.append(copy.deepcopy({k: v for k, v in kw.items() if k != 'messages'}) |
                          {'messages': copy.deepcopy(kw['messages'])})
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return FakeStream(r)


class FakeRobot(RobotPort):
    def __init__(self):
        self.intents, self.stops, self.places = [], 0, []
        self.result = {}

    def run_intent(self, intent, text):
        self.intents.append(intent)
        return len(self.intents)

    def stop(self):
        self.stops += 1

    def go_to_place(self, name):
        if name != 'ห้องครัว':
            raise ValueError('ไม่มีสถานที่นี้')
        self.places.append(name)
        return 'เริ่มเดินไปห้องครัวแล้ว'

    def status(self):
        return {'เวลา': '2026-12-01 10:00', 'สถานที่ที่บันทึกไว้': ['ห้องครัว']}

    def action_result(self, action_id):
        return self.result.get(action_id, 'กำลังทำอยู่')


def agent(replies, **kw):
    robot = FakeRobot()
    client = FakeClient(replies)
    a = ChatAgent(robot, ['dance', 'shake'], {'dance': 'เต้นรำ', 'shake': 'ส่าย'}, client=client, **kw)
    return a, robot, client


def test_pure_chat_and_memory():
    a, robot, client = agent([msg(text('สวัสดีครับ ผมชื่อลูน่าครับ')), msg(text('คุณชื่อบีมครับ'))])
    partial = []
    reply, intents = a.ask('สวัสดี ฉันชื่อบีม', on_partial=partial.append)
    assert reply == 'สวัสดีครับ ผมชื่อลูน่าครับ' and intents == [] and partial[-1] == reply
    reply, _ = a.ask('ฉันชื่ออะไร')
    assert reply == 'คุณชื่อบีมครับ'
    # history ส่งต่อครบ และ system/tools เหมือนเดิมทุกครั้ง (cache + thinking ใช้ต่อได้)
    second = client.calls[1]
    assert [m['role'] for m in second['messages']] == ['user', 'assistant', 'user']
    assert client.calls[0]['system'] == second['system'] and client.calls[0]['tools'] == second['tools']
    assert second['fallbacks'] == 'default' and 'server-side-fallback-2026-07-01' in second['betas']
    assert second['output_config'] == {'effort': 'low'}


def test_action_tool_runs_without_second_call_and_result_rides_next_turn():
    a, robot, client = agent([
        msg(text('ได้เลยครับ เดินหน้าหนึ่งเมตร'), tool('t1', 'move_robot', {'kind': 'move', 'dir': 'forward', 'dist': 1})),
        msg(text('เดินไปหนึ่งเมตรเรียบร้อยครับ')),
    ])
    reply, intents = a.ask('เดินไปข้างหน้าเมตรนึง')
    assert reply == 'ได้เลยครับ เดินหน้าหนึ่งเมตร'
    assert robot.intents == [{'action': 'move', 'dir': 'forward', 'dist': 1.0}] == intents
    assert len(client.calls) == 1                     # ไม่รอ Claude รอบสอง
    robot.result[1] = 'ทำเสร็จแล้ว'
    a.ask('ไปถึงยัง')
    first = client.calls[1]['messages'][-1]['content']
    assert first[0]['type'] == 'tool_result' and first[0]['tool_use_id'] == 't1'
    assert 'ทำเสร็จแล้ว' in first[0]['content'] and first[1] == {'type': 'text', 'text': 'ไปถึงยัง'}


def test_action_without_text_uses_template():
    a, robot, _ = agent([msg(tool('t1', 'dance', {'name': 'shake'}))])
    reply, _ = a.ask('ส่ายหน่อย')
    assert reply == 'ได้เลย เต้นท่าส่ายครับ' and robot.intents[0]['name'] == 'shake'


def test_info_tool_continues_and_pairs_every_tool_use():
    a, robot, client = agent([
        msg(text('เดี๋ยวดูให้ครับ'), tool('s1', 'get_robot_status', {}), tool('m1', 'stop_robot', {})),
        msg(text('ตอนนี้สิบโมงครับ')),
    ])
    reply, intents = a.ask('กี่โมงแล้ว แล้วก็หยุดก่อน')
    assert reply == 'เดี๋ยวดูให้ครับ ตอนนี้สิบโมงครับ'
    assert robot.stops == 1 and intents == [{'action': 'stop'}]
    results = client.calls[1]['messages'][-1]['content']
    assert sorted(r['tool_use_id'] for r in results) == ['m1', 's1']   # ทุก tool_use มีคู่
    assert a.pending == []


def test_invalid_tool_input_is_reported_back():
    a, robot, client = agent([
        msg(tool('t1', 'move_robot', {'kind': 'rotate', 'dir': 'forward', 'angle': 90})),
        msg(text('ขอโทษครับ หมุนได้แค่ซ้ายหรือขวาครับ')),
    ])
    reply, _ = a.ask('หมุนไปข้างหน้า')
    assert robot.intents == [] and 'ซ้ายหรือขวา' in reply
    err = client.calls[1]['messages'][-1]['content'][0]
    assert err['is_error'] and 'ทำไม่ได้' in err['content']


def test_go_to_place_unknown_name():
    a, robot, client = agent([msg(tool('g', 'go_to_place', {'name': 'ดาวอังคาร'})), msg(text('ไม่มีที่นั่นครับ'))])
    reply, _ = a.ask('ไปดาวอังคาร')
    assert robot.places == [] and reply == 'ไม่มีที่นั่นครับ'


def test_note_command_flushes_pending_and_keeps_order():
    a, robot, client = agent([msg(text('ได้ครับ'), tool('t1', 'dance', {'name': 'dance'})), msg(text('โอเคครับ'))])
    a.ask('เต้นหน่อย')
    a.note_command('หยุด', 'หยุดแล้วครับ')
    a.ask('ขอบคุณ')
    roles = [m['role'] for m in client.calls[1]['messages']]
    assert roles == ['user', 'assistant', 'user', 'assistant', 'user']
    assert client.calls[1]['messages'][2]['content'][0]['type'] == 'tool_result'


def test_long_history_restarts_as_plain_text():
    replies = [msg(text(f'ตอบ {i}')) for i in range(6)]
    a, robot, client = agent(replies, max_messages=6, keep_tail=2)
    for i in range(6):
        a.ask(f'ถาม {i}')
    last = client.calls[-1]['messages']
    assert last[0]['role'] == 'user' and 'โดยย่อ' in last[0]['content'][0]['text']
    assert all(not isinstance(b, NS) for m in last[:1] for b in m['content'])


def test_connection_error_becomes_chat_error():
    import anthropic
    import httpx2 as httpx
    err = anthropic.APIConnectionError(request=httpx.Request('POST', 'https://api.anthropic.com'))
    a, _, _ = agent([err])
    with pytest.raises(ChatError):
        a.ask('สวัสดี')
