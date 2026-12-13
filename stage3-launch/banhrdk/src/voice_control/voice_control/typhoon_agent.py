# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""คุยแบบ AI ด้วย Typhoon API (SCB10X) — ฟรี, โมเดลภาษาไทย, API แบบเดียวกับ OpenAI chat completions

https://docs.opentyphoon.ai  (base URL https://api.opentyphoon.ai/v1, Authorization: Bearer <key>)
- ฟรี แต่จำกัด 5 req/s, 200 req/min ต่อโมเดล และ prompt + คำตอบรวมกันไม่เกิน 8192 token
  -> history เก็บสั้นๆ ตามจำนวนตัวอักษร (history_chars)
- tool / ข้อความระบบ / ตรรกะสั่งหุ่น ใช้ร่วมกับ chat_agent (Claude) ทั้งหมด
- คำสั่งเคลื่อนที่ไม่ต้องเรียก API รอบสองเหมือนกัน: ผลจริงจะส่งเป็น role "tool" ก่อนข้อความถัดไปของผู้ใช้
- ผู้ให้บริการเก็บข้อมูลการใช้งาน (ตาม FAQ ของ Typhoon) อย่าพูดข้อมูลส่วนตัวที่ไม่อยากส่งออกไป
"""
import json
import re
import time

import requests

from .chat_agent import ACTION_TOOLS, SYSTEM_PROMPT, ChatAgent, ChatError, _tools, build_profile, template_reply

TYPHOON_URL = 'https://api.opentyphoon.ai/v1'
TYPHOON_MODEL = 'typhoon-v2.5-30b-a3b-instruct'

EXTRA_RULES = """
- ถ้าจะสั่งหุ่น ต้องเรียก tool จริงๆ เท่านั้น ห้ามเขียนชื่อ tool หรือ JSON ลงในคำตอบ
- คุณเป็นผู้ชาย ลงท้ายด้วย "ครับ" เท่านั้น ห้ามใช้ "ค่ะ" หรือ "คะ"
"""

# Typhoon บางครั้ง "เขียน" ท่าทางลงในข้อความ เช่น "(express happy)" แทนการเรียก tool
_FAKE_EXPRESS = re.compile(r'[\(\[]?\s*express\s*[\(:=\s]\s*["\']?(hello|happy|yes|no|sad)["\']?\s*[\)\]]*', re.I)


MAX_HISTORY = 36


def split_fake_express(text):
    """คืน (ข้อความที่ตัดท่าทางออกแล้ว, [emotion...])"""
    found = [m.lower() for m in _FAKE_EXPRESS.findall(text or '')]
    clean = _FAKE_EXPRESS.sub(' ', text or '') if found else (text or '')
    clean = re.sub(r'ค่ะ|คะ(?=[\s.!?]|$)', 'ครับ', clean)
    return re.sub(r'\s+', ' ', clean).strip(), found


def openai_tools(dance_names):
    return [{'type': 'function', 'function': {
        'name': t['name'], 'description': t['description'], 'parameters': t['input_schema']}}
        for t in _tools(dance_names)]


class TyphoonAgent(ChatAgent):
    def __init__(self, robot, dance_names, dance_titles=None, name='ลูลู่', model=TYPHOON_MODEL,
                 api_key='', base_url=TYPHOON_URL, timeout=20.0, max_tokens=400, temperature=0.4,
                 history_chars=3500, idle_reset=1800.0, max_rounds=3, stream=True, defaults=None,
                 session=None, logger=None, profile=''):
        if not api_key:
            raise ChatError('ไม่มี Typhoon API key')
        self.robot = robot
        self.dance_names = list(dance_names)
        self.dance_titles = dance_titles or {}
        self.model, self.timeout, self.max_tokens = model, float(timeout), int(max_tokens)
        self.temperature, self.stream = float(temperature), bool(stream)
        self.history_chars, self.idle_reset, self.max_rounds = int(history_chars), float(idle_reset), int(max_rounds)
        self.defaults = defaults or {}
        self.log = logger
        self.url = base_url.rstrip('/') + '/chat/completions'
        self.http = session or requests.Session()
        self.http.headers.update({'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'})
        self.system = {'role': 'system',
                       'content': SYSTEM_PROMPT.format(name=name, profile=build_profile(name, profile)) + EXTRA_RULES}
        self.tools = openai_tools(self.dance_names)
        self.messages = []
        self.pending = []
        self.last_turn = 0.0

    # ------------------------------------------------------------ history
    def _flush_pending(self):
        out = []
        for tool_id, action_id, text in self.pending:
            result = text if action_id is None else f'{text} · สถานะล่าสุด: {self.robot.action_result(action_id)}'
            out.append({'role': 'tool', 'tool_call_id': tool_id, 'content': result})
        self.pending = []
        return out

    def _size(self):
        return sum(len(m.get('content') or '') + len(json.dumps(m.get('tool_calls', ''), ensure_ascii=False))
                   for m in self.messages)

    def _maybe_reset(self):
        now = time.monotonic()
        if self.messages and now - self.last_turn > self.idle_reset:
            self._info('chat: เงียบนาน เริ่มบทสนทนาใหม่')
            self.messages, self.pending = [], []
        self.last_turn = now

    def _trim(self):
        """ตัดบทสนทนาเก่าทิ้งทีละช่วง (เริ่มที่ข้อความผู้ใช้เสมอ ไม่ให้เหลือ tool message ลอยๆ)"""
        # Typhoon รับไม่เกิน 50 messages ต่อคำขอ (เกิน = 422) -> เก็บประวัติไม่เกิน MAX_HISTORY
        # เผื่อ system + ข้อความที่เพิ่มระหว่างเรียก tool อีกหลายรอบ
        while self._size() > self.history_chars or len(self.messages) > MAX_HISTORY:
            cut = next((i for i in range(1, len(self.messages)) if self.messages[i]['role'] == 'user'), None)
            if cut is None:
                break
            self.messages = self.messages[cut:]

    def note_command(self, user_text, reply):
        self._maybe_reset()
        self.messages += self._flush_pending()
        self.messages.append({'role': 'user', 'content': user_text})
        self.messages.append({'role': 'assistant', 'content': reply})
        self._trim()

    # ------------------------------------------------------------ API
    def _post(self, on_text):
        body = {'model': self.model, 'messages': [self.system] + self.messages, 'tools': self.tools,
                'max_tokens': self.max_tokens, 'temperature': self.temperature, 'stream': self.stream}
        for attempt in range(3):
            try:
                r = self.http.post(self.url, json=body, timeout=self.timeout, stream=self.stream)
            except requests.RequestException as e:
                raise ChatError(f'เชื่อมต่อ Typhoon ไม่ได้: {e}') from None
            if r.status_code == 429 and attempt < 2:      # เกินโควตาฟรี -> รอแล้วลองใหม่
                time.sleep(1.0 * (attempt + 1))
                continue
            if r.status_code != 200:
                try:
                    detail = r.json().get('error', {}).get('message', r.text[:200])
                except ValueError:
                    detail = r.text[:200]
                raise ChatError(f'Typhoon API ผิดพลาด {r.status_code}: {detail}')
            return self._read_stream(r, on_text) if self.stream else self._read_json(r.json(), on_text)
        raise ChatError('Typhoon ถูกจำกัดอัตรา (ฟรี 200 ครั้ง/นาที) ลองใหม่อีกครู่')

    @staticmethod
    def _read_json(data, on_text):
        msg = data['choices'][0]['message']
        text = msg.get('content') or ''
        if text:
            on_text(text)
        return text, msg.get('tool_calls') or [], data['choices'][0].get('finish_reason')

    @staticmethod
    def _read_stream(r, on_text):
        text, calls, finish = '', {}, None
        for line in r.iter_lines(decode_unicode=True):
            if not line or not line.startswith('data:'):
                continue
            data = line[5:].strip()
            if data == '[DONE]':
                break
            try:
                chunk = json.loads(data)
            except ValueError:
                continue
            for ch in chunk.get('choices') or []:
                d = ch.get('delta') or {}
                if d.get('content'):
                    text += d['content']
                    on_text(text)
                for tc in d.get('tool_calls') or []:
                    c = calls.setdefault(tc.get('index', 0), {'id': '', 'type': 'function',
                                                              'function': {'name': '', 'arguments': ''}})
                    c['id'] = tc.get('id') or c['id']
                    f = tc.get('function') or {}
                    c['function']['name'] += f.get('name') or ''
                    c['function']['arguments'] += f.get('arguments') or ''
                finish = ch.get('finish_reason') or finish
        return text, [calls[i] for i in sorted(calls)], finish

    def ask(self, user_text, on_partial=lambda _t: None):
        self._maybe_reset()
        self.messages += self._flush_pending()
        self.messages.append({'role': 'user', 'content': user_text})
        self._trim()
        spoken, intents = [], []
        for _round in range(self.max_rounds):
            shown = ' '.join(spoken)
            text, calls, finish = self._post(
                lambda t: on_partial((shown + ' ' + split_fake_express(t)[0]).strip()))
            text, fake = split_fake_express(text)
            if fake and not any(c['function']['name'] == 'express' for c in calls):
                ok, _c, _aid, intent = self._run_tool('express', {'emotion': fake[0]}, user_text)
                if ok and intent:
                    intents.append(intent)
            if text:
                spoken.append(text)
            for i, c in enumerate(calls):
                c['id'] = c.get('id') or f'call_{int(time.time() * 1000)}_{i}'
            assistant = {'role': 'assistant', 'content': text or None}
            if calls:
                assistant['tool_calls'] = calls
            self.messages.append(assistant)
            if not calls:
                break
            if finish == 'length':                        # arguments ถูกตัด -> ห้ามทำ
                self.messages += [{'role': 'tool', 'tool_call_id': c['id'], 'content': 'ถูกตัด ไม่ได้ทำ'}
                                  for c in calls]
                break
            results, need_reply = [], False
            for c in calls:
                name = c['function']['name']
                try:
                    args = json.loads(c['function']['arguments'] or '{}')
                except ValueError:
                    args = None
                ok, content, action_id, intent = self._run_tool(name, args, user_text)
                if intent:
                    intents.append(intent)
                if name in ACTION_TOOLS and ok:
                    self.pending.append((c['id'], action_id, content))
                else:
                    need_reply = True
                    results.append({'role': 'tool', 'tool_call_id': c['id'],
                                    'content': content if ok else f'ผิดพลาด: {content}'})
            if not need_reply:
                if not text:
                    spoken.append(template_reply(intents, self.dance_titles))
                break
            self.messages += self._flush_pending() + results
        return ' '.join(spoken).strip() or 'ครับ', intents
