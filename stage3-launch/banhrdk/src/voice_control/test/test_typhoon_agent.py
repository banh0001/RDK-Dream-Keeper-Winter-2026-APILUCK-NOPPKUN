# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""typhoon_agent: SSE streaming, tool_calls, ลำดับ history แบบ OpenAI (ใช้ session ปลอม ไม่ต่อเน็ต)"""
import copy
import json

import pytest

from voice_control.chat_agent import ChatError
from voice_control.typhoon_agent import TyphoonAgent

from test_chat_agent import FakeRobot


def sse(*chunks):
    lines = [f'data: {json.dumps(c, ensure_ascii=False)}' for c in chunks] + ['data: [DONE]']
    return lines


def text_chunks(t, finish='stop'):
    half = len(t) // 2
    return [{'choices': [{'delta': {'content': t[:half]}}]},
            {'choices': [{'delta': {'content': t[half:]}, 'finish_reason': finish}]}]


def call_chunks(id_, name, args, text=''):
    a = json.dumps(args, ensure_ascii=False)
    out = text_chunks(text, None) if text else []
    out += [{'choices': [{'delta': {'tool_calls': [{'index': 0, 'id': id_, 'type': 'function',
                                                   'function': {'name': name, 'arguments': a[:5]}}]}}]},
            {'choices': [{'delta': {'tool_calls': [{'index': 0, 'function': {'arguments': a[5:]}}]},
                          'finish_reason': 'tool_calls'}]}]
    return out


class Resp:
    def __init__(self, status, lines=None, body=None):
        self.status_code, self.lines, self.body = status, lines or [], body or {}
        self.text = json.dumps(self.body)

    def iter_lines(self, decode_unicode=True):
        yield from self.lines

    def json(self):
        return self.body


class FakeSession:
    def __init__(self, responses):
        self.responses, self.calls, self.headers = list(responses), [], {}

    def post(self, url, json=None, timeout=None, stream=None):
        self.calls.append(copy.deepcopy(json))
        return self.responses.pop(0)


def agent(responses, **kw):
    robot, s = FakeRobot(), FakeSession(responses)
    a = TyphoonAgent(robot, ['dance', 'shake'], {'dance': 'เต้นรำ', 'shake': 'ส่าย'}, api_key='k', session=s, **kw)
    return a, robot, s


def test_chat_streams_and_remembers():
    a, robot, s = agent([Resp(200, sse(*text_chunks('สวัสดีครับ'))), Resp(200, sse(*text_chunks('คุณชื่อบีมครับ')))])
    parts = []
    assert a.ask('สวัสดี ฉันชื่อบีม', parts.append) == ('สวัสดีครับ', [])
    assert parts[-1] == 'สวัสดีครับ' and len(parts) == 2
    a.ask('ฉันชื่ออะไร')
    sent = s.calls[1]
    assert sent['model'] == 'typhoon-v2.5-30b-a3b-instruct' and sent['stream'] is True
    assert [m['role'] for m in sent['messages']] == ['system', 'user', 'assistant', 'user']
    assert sent['tools'][0]['type'] == 'function' and 'eager_input_streaming' not in sent['tools'][0]['function']
    assert s.headers['Authorization'] == 'Bearer k'


def test_action_tool_one_call_then_result_before_next_user():
    a, robot, s = agent([
        Resp(200, sse(*call_chunks('c1', 'move_robot', {'kind': 'strafe', 'dir': 'left', 'dist': 0.7},
                                   text='ได้ครับ สไลด์ซ้าย'))),
        Resp(200, sse(*text_chunks('เรียบร้อยครับ'))),
    ])
    reply, intents = a.ask('เลื่อนไปซ้ายเจ็ดสิบเซน')
    assert reply == 'ได้ครับ สไลด์ซ้าย' and intents == [{'action': 'strafe', 'dir': 'left', 'dist': 0.7}]
    assert len(s.calls) == 1
    robot.result[1] = 'ทำเสร็จแล้ว'
    a.ask('เสร็จยัง')
    msgs = s.calls[1]['messages']
    assert msgs[2]['tool_calls'][0]['function']['name'] == 'move_robot'
    assert msgs[3]['role'] == 'tool' and msgs[3]['tool_call_id'] == 'c1' and 'ทำเสร็จแล้ว' in msgs[3]['content']
    assert msgs[4] == {'role': 'user', 'content': 'เสร็จยัง'}


def test_status_tool_continues():
    a, robot, s = agent([Resp(200, sse(*call_chunks('c1', 'get_robot_status', {}))),
                         Resp(200, sse(*text_chunks('ตอนนี้สิบโมงครับ')))])
    reply, _ = a.ask('กี่โมงแล้ว')
    assert reply == 'ตอนนี้สิบโมงครับ'
    tool_msg = s.calls[1]['messages'][-1]
    assert tool_msg['role'] == 'tool' and 'ห้องครัว' in tool_msg['content']


def test_bad_arguments_reported():
    a, robot, s = agent([Resp(200, sse(*call_chunks('c1', 'move_robot', {'kind': 'move', 'dir': 'up', 'dist': 1}))),
                         Resp(200, sse(*text_chunks('ขอโทษครับ')))])
    a.ask('บินขึ้น')
    assert robot.intents == [] and s.calls[1]['messages'][-1]['content'].startswith('ผิดพลาด')


def test_non_stream_mode():
    body = {'choices': [{'message': {'content': 'ได้ครับ', 'tool_calls': [
        {'id': 'x', 'type': 'function', 'function': {'name': 'dance', 'arguments': '{"name":"shake"}'}}]},
        'finish_reason': 'tool_calls'}]}
    a, robot, s = agent([Resp(200, body=body)], stream=False)
    assert a.ask('ส่ายหน่อย')[0] == 'ได้ครับ' and robot.intents[0]['name'] == 'shake'


def test_rate_limit_retry_then_error(monkeypatch):
    monkeypatch.setattr('time.sleep', lambda _s: None)
    a, _, s = agent([Resp(429, body={'error': {'message': 'rate'}})] * 3)
    with pytest.raises(ChatError):
        a.ask('สวัสดี')
    assert len(s.calls) == 3


def test_history_trim_keeps_user_first():
    replies = [Resp(200, sse(*text_chunks('ตอบยาว ' * 30))) for _ in range(6)]
    a, _, s = agent(replies, history_chars=400)
    for i in range(6):
        a.ask(f'คำถามที่ {i}')
    msgs = s.calls[-1]['messages']
    assert msgs[1]['role'] == 'user' and msgs[-1]['content'] == 'คำถามที่ 5' and len(msgs) < 12


def test_many_short_commands_stay_under_api_limit():
    # คำสั่งเสียงสั้นๆ ถูกจดลงประวัติทุกครั้ง: 60 คำสั่ง -> ต้องไม่เกิน 50 messages (Typhoon ตอบ 422)
    a, _, s = agent([Resp(200, sse(*text_chunks('ได้ครับ')))])
    for i in range(60):
        a.note_command(f'หมุน {i}', 'ได้ครับ')
    a.ask('สวัสดี')
    msgs = s.calls[-1]['messages']
    assert len(msgs) <= 50 and msgs[1]['role'] == 'user' and msgs[-1]['content'] == 'สวัสดี'


def test_missing_key():
    with pytest.raises(ChatError):
        TyphoonAgent(FakeRobot(), ['dance'], api_key='')
