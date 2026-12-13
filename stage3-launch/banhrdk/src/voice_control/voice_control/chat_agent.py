# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""คุยแบบ AI จริง (Claude) ที่สั่งหุ่นได้ด้วย tool

- จำบทสนทนา (history แบบ append-only: system/tools ตายตัวตลอด session เพื่อให้ prompt cache
  และ thinking block ใช้ต่อได้ ข้อมูลที่เปลี่ยนเรื่อยๆ ให้ถามผ่าน tool get_robot_status แทน)
- คำสั่งเคลื่อนที่ (move/dance/stop/follow/find/go_to_place) ทำทันทีและไม่ต้องเรียก API รอบสอง:
  พูดประโยคที่ Claude เขียนก่อนเรียก tool แล้วเก็บ tool_result ไว้แนบหน้าข้อความถัดไปของผู้ใช้
  (พร้อมสถานะจริงล่าสุด เช่น ทำเสร็จ/ถูกหยุด) -> ตอบเร็ว ไม่ต้องรอ 2 รอบ
- tool ที่ต้องได้ข้อมูลกลับ (get_robot_status) หรือ tool ที่ผิดพลาด -> เรียกต่อทันที (สูงสุด max_rounds)
- history ยาวเกิน max_messages -> เริ่มใหม่จากบทสนทนาล่าสุดแบบข้อความล้วน (ไม่ replay thinking/tool เก่า)

ส่วนที่คุยกับ ROS อยู่ใน RobotPort (intent_node เป็นคนให้) ทำให้ทดสอบได้โดยไม่ต้องมี ROS / API
"""
import json
import os
import time

from .intent_schema import IntentError, describe_intent, validate_intent

DEFAULT_MODEL = 'claude-opus-5-5'

SYSTEM_PROMPT = """คุณคือ "{name}" หุ่นยนต์ล้อแมคคานัมตัวเล็ก (เคลื่อนที่ได้ทุกทิศ: เดินหน้า ถอย สไลด์ข้าง เฉียง หมุนอยู่กับที่)
ของนักศึกษาวิศวกรรม มจพ. คุณคุยกับคนผ่านไมค์มือถือ คำพูดของผู้ใช้มาจากระบบถอดเสียงภาษาไทย จึงอาจสะกดผิด/คำพ้องเสียง
(เช่น "เสี่ยงซ้าย" = เฉียงซ้าย, "เส้น" = เต้น, "ทราย" = ส่าย, "เดือนหน้า" = เดินหน้า) ให้เดาความหมายที่น่าจะเป็นที่สุดจากบริบท

วิธีตอบ:
- คำตอบของคุณจะถูกอ่านออกเสียงด้วย TTS: พูดภาษาไทยเป็นธรรมชาติ เป็นกันเอง สุภาพ ลงท้าย "ครับ"
- สั้นๆ 1–2 ประโยค (ไม่เกิน ~40 คำ) เว้นแต่ผู้ใช้ขอให้อธิบายยาว
- ห้ามใช้ markdown, bullet, emoji, สัญลักษณ์พิเศษ หรือ URL; เขียนตัวเลขแบบที่อ่านออกเสียงได้
- คุยเรื่องทั่วไปได้ (ตอบคำถาม เล่นมุก ให้กำลังใจ) แต่ถ้าไม่แน่ใจข้อเท็จจริงให้บอกตรงๆ
- คุณไม่มีอินเทอร์เน็ตและไม่รู้ข่าวปัจจุบัน; เวลา/วันที่ ถามได้จาก get_robot_status

การสั่งหุ่น:
- เมื่อผู้ใช้ต้องการให้หุ่นทำอะไร ให้เรียก tool ที่ตรงที่สุด ไม่ต้องถามยืนยันถ้าคำสั่งชัดและปลอดภัย
- พูดประโยคสั้นๆ บอกว่าจะทำอะไร "ก่อน" เรียก tool เสมอ (เช่น "ได้เลยครับ เดินหน้าหนึ่งเมตร") เพราะประโยคนี้จะถูกพูดทันที
- คำสั่งเคลื่อนที่จะทำงานต่อเนื่องหลังคุณพูด ผลจริง (เสร็จ/ถูกหยุด/ผิดพลาด) จะแนบมาใน tool_result ตอนผู้ใช้พูดครั้งถัดไป
- ไม่ระบุระยะ: ใช้ 0.5 เมตร, ไม่ระบุมุม: 90 องศา, "นิดเดียว" = 0.2 เมตร หรือ 30 องศา, "รอบตัว" = 360 องศา
- ระยะต่อคำสั่งไม่เกิน 3 เมตร ถ้าขอไกลกว่านั้นให้บอกว่าทำได้ทีละไม่เกิน 3 เมตร หรือแนะนำให้ใช้ go_to_place
- ถ้าผู้ใช้บอกให้หยุด/พอ/เดี๋ยวก่อน ให้เรียก stop_robot ทันที
- ไปยังสถานที่ที่ตั้งชื่อไว้ (เช่น ห้องครัว) ใช้ go_to_place; ถ้าไม่รู้ว่ามีที่ไหนบ้าง ให้เรียก get_robot_status ก่อน
- ห้ามแต่งว่าหุ่นทำอะไรไปแล้วถ้ายังไม่ได้เรียก tool

การมองเห็นและความจำ:
- ถามว่าเห็นอะไร/มีใครอยู่ไหม/ข้างหน้ามีอะไร/ห่างเท่าไหร่ -> เรียก look_around แล้วตอบจากผลจริงเท่านั้น ห้ามเดา
  (ถ้าผลบอกระยะ ให้พูดระยะด้วย เช่น "ห่างประมาณ 1.5 เมตรครับ")
- ถามว่าของอยู่ไหน/เคยเห็นไหม -> เรียก where_is แล้วถามต่อว่าจะให้พาไปไหม (ถ้าตอบตกลงใช้ track_object mode find)
- ให้ตามหา/ไปหาของ -> track_object mode find ทันที (หุ่นจะหมุนหา ย้ายจุดหาเองถ้าไม่เจอ แล้วเดินเข้าไปใกล้)
  ถ้าผู้ใช้พูดว่า "อันนี้/สิ่งนี้" โดยไม่บอกชื่อ ให้เรียก look_around ก่อน แล้วเลือกของที่อยู่ตรงหน้า/ใหญ่สุดที่ไม่ใช่คน
  ตามหาได้เฉพาะของที่ YOLO รู้จัก (COCO 80 ชนิด) ถ้าของไม่อยู่ในนั้น (เช่น กุญแจ ปากกา) ให้บอกตรงๆ และเสนอของที่ใกล้เคียง

ท่าทาง:
- ใช้ express ประกอบคำพูดได้เมื่อเหมาะ (ต้องพูดด้วยเสมอ ห้ามทำท่าเฉยๆ) เช่น ถูกทักทาย -> hello, ถูกชม/ดีใจ -> happy, ตอบรับ -> yes, ปฏิเสธ -> no,
  เสียใจ/ขอโทษ -> sad; ไม่ต้องทำทุกประโยค และห้ามใช้ตอนกำลังเดินตาม/นำทาง/เคลื่อนที่อยู่
{profile}"""


GESTURES = {'hello': 'gesture_hello', 'happy': 'gesture_happy', 'yes': 'gesture_yes', 'no': 'gesture_no',
            'sad': 'gesture_sad'}


GESTURE_SAY = {'gesture_hello': 'สวัสดีครับ', 'gesture_happy': 'ขอบคุณครับ', 'gesture_yes': 'ได้ครับ',
               'gesture_no': 'ไม่ดีกว่าครับ', 'gesture_sad': 'ไม่เป็นไรครับ'}


def template_reply(intents, dance_titles):
    """AI สั่งหุ่นแต่ไม่พูดอะไร -> ประโยคสำรอง (ท่าทางใช้คำพูดของมันเอง ไม่ใช่ "เต้นท่า...")"""
    words = [GESTURE_SAY.get(i.get('name')) or describe_intent(i, dance_titles) for i in intents]
    return ' '.join(dict.fromkeys(words)) or 'ได้เลยครับ'


def _tools(dance_names):
    gestures = sorted(g for g, d in GESTURES.items() if d in dance_names)
    dance_names = [n for n in dance_names if not n.startswith('gesture_')]
    dirs = ['forward', 'backward', 'left', 'right',
            'forward_left', 'forward_right', 'backward_left', 'backward_right']
    return [
        {
            'name': 'move_robot',
            'description': (
                'เคลื่อนหุ่นแบบเปิดลูป 1 ท่า. kind: move=เดินหน้า/ถอย (dir forward|backward, ใช้ dist), '
                'strafe=สไลด์ข้างโดยไม่หมุน (dir left|right, ใช้ dist), '
                'diagonal=เฉียง (dir forward_left|forward_right|backward_left|backward_right, ใช้ dist), '
                'rotate=หมุนอยู่กับที่ (dir left=ทวนเข็ม|right=ตามเข็ม, ใช้ angle). '
                'dist เป็นเมตร (0 < dist <= 3), angle เป็นองศา (0 < angle <= 720), speed ไม่ต้องใส่ถ้าผู้ใช้ไม่ขอช้า/เร็ว '
                '(m/s สำหรับเคลื่อนที่ 0.05–0.3, rad/s สำหรับหมุน 0.2–1.0)'),
            'eager_input_streaming': True,
            'input_schema': {
                'type': 'object',
                'properties': {
                    'kind': {'type': 'string', 'enum': ['move', 'strafe', 'diagonal', 'rotate']},
                    'dir': {'type': 'string', 'enum': dirs},
                    'dist': {'type': 'number'},
                    'angle': {'type': 'number'},
                    'speed': {'type': 'number'},
                },
                'required': ['kind', 'dir'],
            },
        },
        {
            'name': 'dance',
            'description': 'เต้นตามท่าที่ตั้งไว้ (ใช้เมื่อผู้ใช้ขอให้เต้น โชว์ ส่าย หรือทำอะไรสนุกๆ)',
            'eager_input_streaming': True,
            'input_schema': {
                'type': 'object',
                'properties': {'name': {'type': 'string', 'enum': sorted(dance_names)}},
                'required': ['name'],
            },
        },
        {
            'name': 'stop_robot',
            'description': 'หยุดหุ่นทันที ยกเลิกทุกอย่างที่กำลังทำ (เคลื่อนที่ เต้น เดินตาม นำทาง)',
            'eager_input_streaming': True,
            'input_schema': {'type': 'object', 'properties': {}},
        },
        {
            'name': 'track_object',
            'description': (
                'ใช้กล้อง + YOLO + ไลดาร์. mode follow = เดินตามไปเรื่อยๆ จนกว่าจะสั่งหยุด (ปกติใช้กับคน), '
                'mode find = หาแล้วเข้าไปใกล้ ทำครั้งเดียว (ถ้าเคยเห็นวัตถุนั้นบนแผนที่ หุ่นจะเดินไปตรงที่จำไว้เอง). target = ชื่อคลาส COCO ภาษาอังกฤษ '
                'เช่น person, bottle, cup, chair, laptop, cell phone, backpack, dog, cat, book'),
            'eager_input_streaming': True,
            'input_schema': {
                'type': 'object',
                'properties': {
                    'mode': {'type': 'string', 'enum': ['follow', 'find']},
                    'target': {'type': 'string'},
                },
                'required': ['mode', 'target'],
            },
        },
        {
            'name': 'go_to_place',
            'description': ('เดินอัตโนมัติ (Nav2) ไปยังจุดที่บันทึกไว้บนแผนที่ตามชื่อ ต้องเปิดโหมดนำทางบนหน้าเว็บก่อน '
                            'ชื่อต้องตรงกับรายการใน get_robot_status'),
            'eager_input_streaming': True,
            'input_schema': {
                'type': 'object',
                'properties': {'name': {'type': 'string'}},
                'required': ['name'],
            },
        },
        {
            'name': 'get_robot_status',
            'description': ('ดูสถานะปัจจุบัน: วันเวลา, สิ่งที่หุ่นกำลังทำ, โหมดแผนที่/นำทาง, ชื่อสถานที่ที่บันทึกไว้, '
                            'ตำแหน่งบนแผนที่, เป้าหมายที่กำลังไป'),
            'eager_input_streaming': True,
            'input_schema': {'type': 'object', 'properties': {}},
        },
        {
            'name': 'look_around',
            'description': 'ดูภาพจากกล้องตอนนี้ (YOLO): เห็นอะไร กี่ชิ้น อยู่ซ้าย/ขวา/ตรงหน้า และห่างกี่เมตร '
                           '(ใช้ตอบคำถามเรื่องระยะ เช่น ห่างเท่าไหร่ ไกลแค่ไหน)',
            'eager_input_streaming': True,
            'input_schema': {'type': 'object', 'properties': {}},
        },
        {
            'name': 'where_is',
            'description': ('ถามความจำว่าเคยเห็นของชิ้นนี้ที่ไหนบนแผนที่ อยู่ทางไหน ห่างเท่าไร เห็นล่าสุดเมื่อไร. '
                            'target = ชื่อคลาส COCO ภาษาอังกฤษ เช่น bottle, chair, cup, laptop, backpack'),
            'eager_input_streaming': True,
            'input_schema': {'type': 'object', 'properties': {'target': {'type': 'string'}}, 'required': ['target']},
        },
    ] + ([{
        'name': 'express',
        'description': 'ทำท่าทางสั้นๆ อยู่กับที่ประกอบคำพูด (1–2 วินาที)',
        'eager_input_streaming': True,
        'input_schema': {'type': 'object', 'properties': {'emotion': {'type': 'string', 'enum': gestures}},
                         'required': ['emotion']},
    }] if gestures else [])


ACTION_TOOLS = {'move_robot', 'dance', 'stop_robot', 'track_object', 'go_to_place', 'express'}


class ChatError(RuntimeError):
    pass


class RobotPort:
    """สิ่งที่ chat agent สั่ง/ถามหุ่นได้ (intent_node implement)"""

    def run_intent(self, intent, text):           # คืน id ของคำสั่ง
        raise NotImplementedError

    def stop(self):
        raise NotImplementedError

    def go_to_place(self, name):                  # คืนข้อความผล หรือ raise ValueError
        raise NotImplementedError

    def status(self):                             # dict
        raise NotImplementedError

    def action_result(self, action_id):           # ข้อความสถานะจริงของคำสั่งนั้น (ตอนผู้ใช้พูดครั้งถัดไป)
        return 'ส่งคำสั่งแล้ว'

    def look(self):                               # dict สรุปภาพจากกล้องตอนนี้
        return {'กล้อง': 'ไม่รองรับ'}

    def where_is(self, target):                   # dict จากความจำวัตถุ
        return {'ผล': 'ไม่รองรับ'}


def build_profile(name, profile=''):
    """ข้อความแนะนำตัว (ต่อท้าย system prompt) — แก้ได้ใน voice_control.yaml: robot_profile"""
    profile = (profile or '').strip()
    return f'\nข้อมูลของคุณ ({name}) ใช้ตอบเมื่อถูกถามว่าเป็นใคร ใครสร้าง ทำอะไรได้:\n{profile}\n' if profile else ''


def load_api_key(path):
    """ANTHROPIC_API_KEY / ant auth login ใช้ได้เลย; ไฟล์ key เป็นทางเลือกสำหรับรันจาก launch"""
    if os.environ.get('ANTHROPIC_API_KEY') or os.environ.get('ANTHROPIC_AUTH_TOKEN'):
        return None
    path = os.path.expanduser(path or '')
    if path and os.path.isfile(path):
        with open(path, encoding='utf-8') as f:
            key = f.read().strip()
        return key or None
    return None


class ChatAgent:
    def __init__(self, robot: RobotPort, dance_names, dance_titles=None, name='ลูลู่', model=DEFAULT_MODEL,
                 effort='low', fast=False, timeout=20.0, max_messages=40, keep_tail=6, idle_reset=1800.0,
                 max_rounds=3, defaults=None, api_key=None, client=None, logger=None, profile=''):
        self.robot = robot
        self.dance_names = list(dance_names)
        self.dance_titles = dance_titles or {}
        self.model, self.effort, self.fast = model, effort, fast
        self.timeout = float(timeout)
        self.max_messages, self.keep_tail = int(max_messages), int(keep_tail)
        self.idle_reset, self.max_rounds = float(idle_reset), int(max_rounds)
        self.defaults = defaults or {}
        self.log = logger
        # system + tools ตายตัวตลอดอายุ agent (เปลี่ยน = cache และ thinking ใช้ต่อไม่ได้)
        self.system = [{'type': 'text', 'text': SYSTEM_PROMPT.format(name=name, profile=build_profile(name, profile))}]
        self.tools = _tools(self.dance_names)
        self.messages = []
        self.pending = []          # [(tool_use_id, action_id | None, text)] รอแนบหน้าข้อความถัดไป
        self.last_turn = 0.0
        if client is None:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key, timeout=self.timeout, max_retries=1)
        self.client = client

    # ------------------------------------------------------------ history
    def _info(self, msg):
        if self.log:
            self.log.info(msg)

    def _flush_pending(self):
        blocks = []
        for tool_id, action_id, text in self.pending:
            result = text if action_id is None else f'{text} · สถานะล่าสุด: {self.robot.action_result(action_id)}'
            blocks.append({'type': 'tool_result', 'tool_use_id': tool_id, 'content': result})
        self.pending = []
        return blocks

    def _maybe_reset(self):
        now = time.monotonic()
        if self.messages and now - self.last_turn > self.idle_reset:
            self._info('chat: เงียบนาน เริ่มบทสนทนาใหม่')
            self.messages, self.pending = [], []
        elif len(self.messages) > self.max_messages:
            self._compact()
        self.last_turn = now

    def _compact(self):
        """เก็บเฉพาะข้อความล้วนของช่วงท้าย (ไม่มี thinking/tool block เก่า) แล้วเริ่ม history ใหม่"""
        def text_of(b):
            if isinstance(b, dict):
                return b.get('text') if b.get('type') == 'text' else None
            return getattr(b, 'text', None) if getattr(b, 'type', '') == 'text' else None

        lines = []
        for m in self.messages:
            texts = [t for t in map(text_of, m['content']) if t]
            if texts:
                lines.append(('ผู้ใช้' if m['role'] == 'user' else 'หุ่น') + ': ' + ' '.join(texts))
        tail = '\n'.join(lines[-self.keep_tail:])
        self.messages = [{'role': 'user', 'content': [{'type': 'text', 'text':
                          f'(บทสนทนาก่อนหน้านี้โดยย่อ)\n{tail}'}]}] if tail else []
        self.pending = []
        self._info(f'chat: history ยาว -> เริ่มใหม่จากข้อความล่าสุด {self.keep_tail} บรรทัด')

    def note_command(self, user_text, reply):
        """คำสั่งที่ keyword parser ทำไปแล้ว (ไม่ผ่าน Claude) -> จดลง history ให้ Claude รู้บริบท"""
        self._maybe_reset()
        content = self._flush_pending() + [{'type': 'text', 'text': user_text}]
        self.messages.append({'role': 'user', 'content': content})
        self.messages.append({'role': 'assistant', 'content': [{'type': 'text', 'text': reply}]})

    # ------------------------------------------------------------ API
    def _stream(self, on_text):
        kwargs = dict(
            model=self.model, max_tokens=4096, system=self.system, tools=self.tools,
            messages=self.messages, output_config={'effort': self.effort},
            cache_control={'type': 'ephemeral'},
            # คำขอที่ถูก safety classifier ปฏิเสธ -> API ลองโมเดลสำรองที่แนะนำให้เอง
            betas=['server-side-fallback-2026-07-01'], fallbacks='default',
        )
        if self.fast:
            kwargs['speed'] = 'fast'
        text = ''
        with self.client.beta.messages.stream(**kwargs) as stream:
            for event in stream:
                if event.type == 'text':
                    text += event.text
                    on_text(text)
            return stream.get_final_message()

    def ask(self, user_text, on_partial=lambda _t: None):
        """คืน (ข้อความที่ให้หุ่นพูด, [intent ที่สั่งไป]) หรือ raise ChatError"""
        import anthropic
        self._maybe_reset()
        self.messages.append({'role': 'user', 'content': self._flush_pending() + [{'type': 'text', 'text': user_text}]})
        spoken, intents = [], []
        for _round in range(self.max_rounds):
            shown = ' '.join(spoken)
            json_retry = 0
            while True:
                try:
                    msg = self._stream(lambda t: on_partial((shown + ' ' + t).strip()))
                    break
                except ValueError:          # tool input JSON เสีย (eager streaming) -> ขอใหม่ 1 ครั้ง
                    json_retry += 1
                    if json_retry > 1:
                        raise ChatError('Claude ส่ง tool input ที่อ่านไม่ได้') from None
                except anthropic.APIConnectionError as e:
                    raise ChatError(f'เชื่อมต่อ Claude ไม่ได้: {e}') from None
                except anthropic.RateLimitError:
                    raise ChatError('Claude ถูกจำกัดอัตรา (rate limit) ลองใหม่อีกครู่') from None
                except anthropic.APIStatusError as e:
                    raise ChatError(f'Claude API ผิดพลาด {e.status_code}: {e.message}') from None
            if msg.stop_reason == 'refusal':
                return 'ขอโทษครับ เรื่องนี้ผมช่วยไม่ได้ครับ', intents
            text = ''.join(b.text for b in msg.content if b.type == 'text').strip()
            if text:
                spoken.append(text)
            tool_uses = [b for b in msg.content if b.type == 'tool_use']
            self.messages.append({'role': 'assistant', 'content': msg.content})
            if not tool_uses:
                break
            if msg.stop_reason == 'max_tokens':       # input ถูกตัด -> ห้ามทำ
                self.messages.append({'role': 'user', 'content': [
                    {'type': 'tool_result', 'tool_use_id': b.id, 'is_error': True, 'content': 'input ถูกตัด ไม่ได้ทำ'}
                    for b in tool_uses]})
                break
            results, need_reply = [], False
            for b in tool_uses:
                ok, content, action_id, intent = self._run_tool(b.name, b.input, user_text)
                if intent:
                    intents.append(intent)
                if b.name in ACTION_TOOLS and ok:
                    self.pending.append((b.id, action_id, content))
                else:
                    need_reply = True
                    results.append({'type': 'tool_result', 'tool_use_id': b.id, 'content': content,
                                    **({} if ok else {'is_error': True})})
            if not need_reply:
                # ทุก tool เป็นคำสั่งที่เริ่มทำแล้ว: ไม่ต้องรอ Claude รอบสอง ผลจะแนบไปกับข้อความถัดไป
                if not text:
                    spoken.append(template_reply(intents, self.dance_titles))
                break
            # มี tool ที่ต้องได้คำตอบ: คำสั่งที่สั่งไปแล้วในรอบนี้ต้องส่ง result ด้วย (ทุก tool_use ต้องมีคู่)
            results = self._flush_pending() + results
            self.messages.append({'role': 'user', 'content': results})
        reply = ' '.join(spoken).strip() or 'ครับ'
        return reply, intents

    # ------------------------------------------------------------ tools
    def _run_tool(self, name, args, user_text):
        """คืน (ok, ข้อความผล, action_id, intent)"""
        if not isinstance(args, dict):
            return False, json.dumps({'INVALID_JSON': str(args)}), None, None
        try:
            if name == 'move_robot':
                data = {'action': args.get('kind'), 'dir': args.get('dir'), 'dist': args.get('dist'),
                        'angle': args.get('angle'), 'speed': args.get('speed')}
                return self._intent(data, user_text)
            if name == 'dance':
                return self._intent({'action': 'dance', 'name': args.get('name')}, user_text)
            if name == 'track_object':
                return self._intent({'action': args.get('mode'), 'target': args.get('target')}, user_text)
            if name == 'stop_robot':
                self.robot.stop()
                return True, 'หยุดแล้ว', None, {'action': 'stop'}
            if name == 'go_to_place':
                place = str(args.get('name') or '').strip()
                if not place:
                    raise ValueError('ต้องระบุชื่อสถานที่')
                return True, self.robot.go_to_place(place), None, None
            if name == 'get_robot_status':
                return True, json.dumps(self.robot.status(), ensure_ascii=False), None, None
            if name == 'look_around':
                return True, json.dumps(self.robot.look(), ensure_ascii=False), None, None
            if name == 'where_is':
                return True, json.dumps(self.robot.where_is(str(args.get('target') or '')), ensure_ascii=False), \
                    None, None
            if name == 'express':
                gesture = GESTURES.get(args.get('emotion'))
                if gesture not in self.dance_names:
                    raise ValueError(f'ไม่มีท่า {args.get("emotion")}')
                return self._intent({'action': 'dance', 'name': gesture}, user_text)
            return False, f'ไม่มี tool ชื่อ {name}', None, None
        except (IntentError, ValueError) as e:
            return False, f'ทำไม่ได้: {e}', None, None

    def _intent(self, data, user_text):
        intent = validate_intent(data, dance_names=self.dance_names, defaults=self.defaults)
        action_id = self.robot.run_intent(intent, user_text)
        return True, f'เริ่ม{describe_intent(intent, self.dance_titles).removesuffix("ครับ").strip()}แล้ว', \
            action_id, intent
