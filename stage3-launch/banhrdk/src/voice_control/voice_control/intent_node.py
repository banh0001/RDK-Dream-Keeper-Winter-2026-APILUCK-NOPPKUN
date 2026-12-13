# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""intent_node: /voice/text -> /voice/intent (JSON) + /voice/reply

ชั้น 1  keyword/regex (keyword_parser)        — ทันที (ออฟไลน์)
        + "ตามหาอันนี้" (ใช้ของที่กล้องเห็น) / "ช่วยหาหน่อย" (ถามกลับว่าหาอะไร)
        + คำตอบสำเร็จรูป config/faq.yaml (ใครสร้าง ทำอะไรได้ ทำงานยังไง เวลา ฯลฯ) — ทันที ไม่ต้องรอ AI
ชั้น 2  chat_engine=claude: คุยแบบ AI จริงด้วย Claude (chat_agent) ซึ่งสั่งหุ่นผ่าน tool ได้
        ต่อ Claude ไม่ได้/ไม่มี API key -> Ollama LLM (llm_parser) แปลงเป็นคำสั่งอย่างเดียวเหมือนเดิม

"หยุด" ถูกจับในชั้น 1 เสมอ: publish /voice/stop ทันที (ไม่ผ่าน LLM)
ข้อความใหม่ทำให้ผล LLM ของข้อความเก่าถูกทิ้ง
"""
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import rclpy
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import Empty, String

from .chat_agent import DEFAULT_MODEL, ChatAgent, ChatError, RobotPort, load_api_key
from .config_utils import load_dances
from .typhoon_agent import TYPHOON_MODEL, TYPHOON_URL, TyphoonAgent
from .follow_control import pick_shown_object
from .intent_schema import IntentError, describe_intent, intent_label, validate_intent
from .keyword_parser import find_keywords, normalize, parse_command, parse_find_request
from .robot_faq import RobotFAQ
from .vision_targets import find_target, th_name
from .robot_senses import PersonGreeter, describe_view, greeting_text, where_is
from .llm_parser import LLMError, OllamaIntentParser
from . import i18n, nav_voice

NOT_UNDERSTOOD = 'ไม่เข้าใจคำสั่ง'


def load_key_file(path):
    path = os.path.expanduser(path or '')
    if path and os.path.isfile(path):
        with open(path, encoding='utf-8') as f:
            return f.read().strip()
    return ''

STATUS_TH = {'running': 'กำลังทำอยู่', 'done': 'ทำเสร็จแล้ว', 'stopped': 'ถูกหยุดก่อนเสร็จ', 'error': 'ผิดพลาด'}


class RosRobot(RobotPort):
    """ให้ chat agent สั่งหุ่นผ่าน topic เดิมของ voice_control"""

    def __init__(self, node):
        self.node = node

    def run_intent(self, intent, text):
        return self.node.run_intent(intent, text)

    def stop(self):
        self.node.pub_stop.publish(Empty())
        self.node.send_nav({'op': 'cancel'})

    def go_to_place(self, name):
        nav = self.node.nav_state or {}
        if nav.get('stack') not in ('ready', 'external'):
            raise ValueError('ระบบนำทางยังไม่เปิด ต้องกด "นำทาง" ในแท็บแผนที่บนหน้าเว็บก่อน')
        places = nav.get('waypoints') or {}
        if name not in places:
            raise ValueError(f'ไม่มีสถานที่ชื่อ "{name}" (มี: {", ".join(places) or "ยังไม่มี"})')
        self.node.send_nav({'op': 'goto', 'name': name})
        return f'เริ่มเดินไป{name}แล้ว (ใช้เวลาสักครู่ ขึ้นกับระยะทาง)'

    def status(self):
        n = self.node
        nav = n.nav_state or {}
        st = n.last_status or {}
        out = {'เวลา': time.strftime('%Y-%m-%d %H:%M'),
               'การเคลื่อนที่': f'{STATUS_TH.get(st.get("state"), "ว่าง")} {st.get("desc", "")}'.strip()}
        if nav:
            out['แผนที่'] = {'โหมด': {'idle': 'ปิด', 'mapping': 'กำลังสร้างแผนที่',
                                      'navigation': 'นำทาง'}.get(nav.get('mode'), nav.get('mode')),
                             'สถานะ': nav.get('stack'), 'แผนที่ที่ใช้': nav.get('map'),
                             'สถานที่ที่บันทึกไว้': list((nav.get('waypoints') or {}).keys()),
                             'ตำแหน่งหุ่น xy(m)': nav.get('robot'),
                             'กำลังไป': (nav.get('goal') or {}).get('name') or nav.get('goal'),
                             'ระยะคงเหลือ m': (nav.get('feedback') or {}).get('dist') if nav.get('goal') else None}
        else:
            out['แผนที่'] = 'ระบบแผนที่ไม่ได้เปิด'
        if n.objects:   # ของที่กล้องเคยเห็นบนแผนที่นี้ ("ไปหา..." จะเดินไปตรงนั้นได้เลย)
            out['วัตถุที่จำตำแหน่งได้'] = [f'{o["th"]} ({o["cls"]}) ที่ x={o["x"]}, y={o["y"]}' for o in n.objects]
        return out

    def look(self):
        return describe_view(self.node.fresh_detections())

    def where_is(self, target):
        return where_is(self.node.objects, target, (self.node.nav_state or {}).get('robot'))

    def action_result(self, action_id):
        st = self.node.status_by_id.get(action_id)
        if not st:
            return 'ยังไม่มีรายงาน'
        return STATUS_TH.get(st.get('state'), st.get('state', '')) + (f' ({st["reason"]})' if st.get('reason') else '')


class IntentNode(Node):
    def __init__(self):
        super().__init__('intent_node')
        self.declare_parameter('dances_file', '')
        self.declare_parameter('use_llm', True)
        self.declare_parameter('ollama_url', 'http://localhost:11434')
        self.declare_parameter('llm_model', 'qwen3:4b')
        self.declare_parameter('llm_timeout', 5.0)
        self.declare_parameter('llm_warmup', True)
        self.declare_parameter('default_dist', 0.5)
        self.declare_parameter('default_angle', 90.0)
        self.declare_parameter('small_dist', 0.2)
        self.declare_parameter('small_angle', 30.0)
        self.declare_parameter('slow_linear', 0.1)
        self.declare_parameter('fast_linear', 0.3)
        self.declare_parameter('slow_angular', 0.4)
        self.declare_parameter('fast_angular', 1.0)
        # คุยแบบ AI (Claude)
        self.declare_parameter('chat_engine', 'typhoon')       # typhoon (ฟรี) | claude (เสียเงิน) | off
        self.declare_parameter('typhoon_model', TYPHOON_MODEL)
        self.declare_parameter('typhoon_key_file', '~/.config/voice_control/typhoon_api_key')
        self.declare_parameter('typhoon_url', TYPHOON_URL)
        self.declare_parameter('typhoon_stream', True)
        self.declare_parameter('claude_model', DEFAULT_MODEL)
        self.declare_parameter('claude_effort', 'low')         # low | medium | high (สูง = คิดนานขึ้น ตอบช้าลง)
        self.declare_parameter('claude_fast', False)           # fast mode: เร็วขึ้น ~2 เท่า ราคา 2 เท่า
        self.declare_parameter('claude_timeout', 20.0)
        self.declare_parameter('anthropic_key_file', '~/.config/voice_control/anthropic_api_key')
        self.declare_parameter('robot_name', 'ลูลู่')
        self.declare_parameter('chat_max_messages', 40)
        self.declare_parameter('chat_idle_reset', 1800.0)     # เงียบเกินกี่วินาที -> เริ่มบทสนทนาใหม่
        self.declare_parameter('robot_profile', '')            # แนะนำตัว/บุคลิก (ต่อท้าย system prompt)
        # ทักทายเองเมื่อเห็นคนเดินเข้ามาใกล้ (ใช้ /yolo/detections)
        self.declare_parameter('greet_on_person', True)
        self.declare_parameter('greet_cooldown', 90.0)         # s ระหว่างการทักแต่ละครั้ง
        self.declare_parameter('greet_min_height', 0.45)       # คนต้องสูงกี่ส่วนของภาพ (ใกล้พอ)
        self.declare_parameter('greet_gesture', True)          # ทำท่า hello ตอนทัก
        # คำตอบสำเร็จรูป (ตอบทันที ไม่ต้องรอ AI)
        self.declare_parameter('use_faq', True)
        self.declare_parameter('faq_file', '')                 # ว่าง = config/faq.yaml ในแพ็กเกจ
        self.declare_parameter('creator_name', '')             # ว่าง = ค่า creator ใน faq.yaml
        self.declare_parameter('pending_find_timeout', 30.0)   # s รอคำตอบหลังถาม "ให้ตามหาอะไรครับ"
        self.declare_parameter('nav_confirm_timeout', 20.0)    # s รอ ใช่/ไม่ (ชื่อจุดซ้ำ, ชื่อไม่ชัด)

        gp = lambda n: self.get_parameter(n).value  # noqa: E731
        self.dances = load_dances(gp('dances_file'))
        self.dance_keywords = {n: d['keywords'] or [n] for n, d in self.dances.items()}
        self.dance_titles = {n: d['title'] for n, d in self.dances.items()}
        self.parser_params = {
            'dist': gp('default_dist'), 'angle': gp('default_angle'),
            'small_dist': gp('small_dist'), 'small_angle': gp('small_angle'),
            'slow_linear': gp('slow_linear'), 'fast_linear': gp('fast_linear'),
            'slow_angular': gp('slow_angular'), 'fast_angular': gp('fast_angular'),
        }

        self.use_llm = bool(gp('use_llm'))
        self.llm = OllamaIntentParser(
            url=gp('ollama_url'), model=gp('llm_model'), timeout=gp('llm_timeout'),
            dance_names=list(self.dances),
            defaults={'dist': gp('default_dist'), 'angle': gp('default_angle')})
        self._pool = ThreadPoolExecutor(max_workers=1)
        self._lock = threading.Lock()
        self._seq = 0

        self.pub_intent = self.create_publisher(String, '/voice/intent', 10)
        self.pub_reply = self.create_publisher(String, '/voice/reply', 10)
        self.pub_stop = self.create_publisher(Empty, '/voice/stop', 10)
        self.pub_partial = self.create_publisher(String, '/voice/reply_partial', 10)
        self.pub_nav = self.create_publisher(String, '/nav/cmd', 10)
        self.create_subscription(String, '/voice/text', self._on_text, 10)
        self.create_subscription(String, '/voice/status', self._on_status, 10)
        self.create_subscription(String, '/nav/state', self._on_nav_state, QoSProfile(   # latched เหมือน nav_node
            depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE))
        self.create_subscription(String, '/objects/state', self._on_objects, 10)
        self.lang = 'th'                  # ภาษาที่เลือกบนหน้าเว็บ (/voice/lang จาก web_server)
        self.create_subscription(String, '/voice/lang', self._on_lang, QoSProfile(
            depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE))
        self.nav_state, self.last_status, self.status_by_id = None, None, {}
        self.objects = []
        # กล้อง/YOLO: subscribe ตลอดถ้าเปิดทักทาย ไม่งั้นเฉพาะตอน look_around ถูกเรียก
        self.det, self.det_time = None, 0.0
        self._det_event = threading.Event()
        self.sub_det = None
        self.greeter = PersonGreeter(min_height=gp('greet_min_height'), cooldown=gp('greet_cooldown'))
        if gp('greet_on_person'):
            self._ensure_det_sub()
        self.chat = self._make_chat()
        self.faq = None
        if gp('use_faq'):
            try:
                self.faq = RobotFAQ.load(gp('faq_file'), name=gp('robot_name'), creator=gp('creator_name'))
            except (OSError, ValueError) as e:
                self.get_logger().warn(f'โหลด faq ไม่ได้: {e}')
        self.pending_find_until = 0.0     # หลังถาม "ให้ตามหาอะไรครับ" -> ประโยคถัดไปที่มีชื่อของ = ตามหาเลย
        self.nav_pending = None           # คำถามยืนยันของคำสั่งนำทาง (nav_voice)
        self.chat_source = 'typhoon' if isinstance(self.chat, TyphoonAgent) else 'claude'

        if self.use_llm and gp('llm_warmup'):
            threading.Thread(target=self._warmup, daemon=True).start()
        self.get_logger().info(
            f'intent_node พร้อม (คุย: {self.chat.model if self.chat else "ปิด"}, '
            f'LLM สำรอง: {gp("llm_model") if self.use_llm else "ปิด"}, '
            f'ท่าเต้น: {", ".join(self.dances)})')

    def _make_chat(self):
        gp = lambda n: self.get_parameter(n).value  # noqa: E731
        engine = gp('chat_engine')
        if engine == 'typhoon':
            key = os.environ.get('TYPHOON_API_KEY') or load_key_file(gp('typhoon_key_file'))
            if not key:
                self.get_logger().warn(
                    'ยังไม่มี Typhoon API key (ฟรี: https://playground.opentyphoon.ai/api-key) -> ปิดโหมดคุย '
                    '(ใส่ key ใน ~/.config/voice_control/typhoon_api_key แล้วรันใหม่)')
                return None
            return TyphoonAgent(RosRobot(self), list(self.dances), self.dance_titles, name=gp('robot_name'),
                                model=gp('typhoon_model'), api_key=key, base_url=gp('typhoon_url'),
                                timeout=gp('claude_timeout'), idle_reset=gp('chat_idle_reset'),
                                stream=bool(gp('typhoon_stream')), profile=gp('robot_profile'),
                                defaults={'dist': gp('default_dist'), 'angle': gp('default_angle')},
                                logger=self.get_logger())
        if engine != 'claude':
            return None
        try:
            import anthropic  # noqa: F401
        except ImportError:
            self.get_logger().warn('ไม่มีแพ็กเกจ anthropic ใน venv -> ปิดโหมดคุย (pip install anthropic)')
            return None
        key = load_api_key(gp('anthropic_key_file'))
        has_cred = key or os.environ.get('ANTHROPIC_API_KEY') or os.environ.get('ANTHROPIC_AUTH_TOKEN') \
            or os.path.isdir(os.path.expanduser('~/.config/anthropic'))
        if not has_cred:
            self.get_logger().warn(
                'ยังไม่มี Claude API key -> ปิดโหมดคุย (ใส่ key ใน ~/.config/voice_control/anthropic_api_key '
                'หรือ export ANTHROPIC_API_KEY แล้วรันใหม่)')
            return None
        try:
            agent = ChatAgent(RosRobot(self), list(self.dances), self.dance_titles, name=gp('robot_name'),
                              model=gp('claude_model'), effort=gp('claude_effort'), fast=bool(gp('claude_fast')),
                              timeout=gp('claude_timeout'), max_messages=gp('chat_max_messages'),
                              idle_reset=gp('chat_idle_reset'), api_key=key, profile=gp('robot_profile'),
                              defaults={'dist': gp('default_dist'), 'angle': gp('default_angle')},
                              logger=self.get_logger())
        except Exception as e:  # noqa: BLE001  ไม่มี credential ฯลฯ -> ใช้แบบเดิม
            self.get_logger().warn(f'เปิดโหมดคุย Claude ไม่ได้: {e} -> ใช้ keyword + LLM เดิม')
            return None
        return agent

    # ---------------- ช่องทางให้ chat agent สั่งหุ่น ----------------
    def run_intent(self, intent, text):
        with self._lock:
            self._seq += 1
            seq = self._seq
        if intent['action'] == 'stop':
            self.pub_stop.publish(Empty())
        routed = self.object_route(intent)
        payload = dict(intent)
        if routed:
            payload['action'] = 'goto_object'
        payload.update({'id': seq, 'text': text, 'source': self.chat_source,
                        'label': intent_label(intent, self.dance_titles) + (' · จำตำแหน่งได้' if routed else ''),
                        'keywords': []})
        self.pub_intent.publish(String(data=json.dumps(payload, ensure_ascii=False)))
        return seq

    def send_nav(self, cmd):
        self.pub_nav.publish(String(data=json.dumps(cmd, ensure_ascii=False)))

    def _on_status(self, msg):
        try:
            st = json.loads(msg.data)
        except json.JSONDecodeError:
            return
        if st.get('state') == 'idle':
            return
        self.last_status = st
        if st.get('id') is not None:
            self.status_by_id[st['id']] = st
            if len(self.status_by_id) > 50:
                self.status_by_id.pop(next(iter(self.status_by_id)))

    def _on_objects(self, msg):
        try:
            self.objects = json.loads(msg.data).get('objects', [])
        except json.JSONDecodeError:
            pass

    def object_route(self, intent):
        """"ไปหาขวด" และเคยเห็นขวดบนแผนที่นี้ + Nav2 พร้อม -> เดินไปตรงนั้นเลย (แทนการหมุนหา) คืนข้อความตอบ หรือ None"""
        if intent.get('action') != 'find' or (self.nav_state or {}).get('stack') not in ('ready', 'external'):
            return None
        obj = next((o for o in self.objects if o.get('cls') == intent.get('target')), None)
        if obj is None:
            return None
        self.send_nav({'op': 'goto_object', 'target': intent['target']})
        return f'ผมจำได้ว่าเห็น{obj["th"]}อยู่แถวนั้น กำลังเดินไปครับ'

    # ---------------- กล้อง / ทักทาย ----------------
    def _ensure_det_sub(self):
        if self.sub_det is None:
            self.sub_det = self.create_subscription(String, '/yolo/detections', self._on_det, 2)

    def _on_det(self, msg):
        try:
            self.det = json.loads(msg.data)
        except json.JSONDecodeError:
            return
        self.det_time = time.monotonic()
        self._det_event.set()
        if self.get_parameter('greet_on_person').value and self.greeter.update(self.det, busy=self._busy()):
            self._greet()

    def fresh_detections(self, max_age=1.0, wait=2.5):
        """ผล YOLO ที่ใหม่กว่า max_age วินาที (รอได้ถึง wait วินาที) หรือ None"""
        self._ensure_det_sub()
        deadline = time.monotonic() + wait
        while time.monotonic() - self.det_time > max_age:
            self._det_event.clear()
            left = deadline - time.monotonic()
            if left <= 0 or not self._det_event.wait(left):
                return None
        return self.det

    def _busy(self):
        st = (self.last_status or {}).get('state')
        nav = self.nav_state or {}
        return st == 'running' or bool(nav.get('goal'))

    def _greet(self):
        text = greeting_text(self.get_parameter('robot_name').value)
        self.get_logger().info(f'เห็นคนเดินเข้ามา -> ทัก: {text}')
        if self.get_parameter('greet_gesture').value and 'gesture_hello' in self.dances:
            self.run_intent({'action': 'dance', 'name': 'gesture_hello'}, '(เห็นคน)')
        self.pub_reply.publish(String(data=text))

    def _on_nav_state(self, msg):
        try:
            self.nav_state = json.loads(msg.data)
        except json.JSONDecodeError:
            pass

    def _warmup(self):
        try:
            self.llm.warmup()
            self.get_logger().info(f'โหลดโมเดล {self.llm.model} แล้ว')
        except LLMError as e:
            self.get_logger().warn(f'warm-up LLM ไม่สำเร็จ: {e}')

    def _on_lang(self, msg):
        self.lang = i18n.norm_lang(msg.data)
        self.get_logger().info(f'ภาษา: {i18n.LANG_NAMES[self.lang]}')

    def _from_other_lang(self, seq, text):
        """อังกฤษ/จีน -> ประโยคไทยมาตรฐานให้ parser เดิม; None = ส่งให้ AI คุยเป็นภาษานั้นแล้ว"""
        th = i18n.to_thai(text, self.lang)
        if th is None and self.nav_pending:                # หุ่นถามว่าหมายถึงจุดไหน -> ตอบเป็นชื่อเลย
            th = i18n.bare(text, self.lang)
        if th in ('ใช่', 'ไม่') and not self.nav_pending:  # "好" / "ok" เฉยๆ ไม่ใช่คำสั่ง
            th = None
        if th is not None:
            self.get_logger().info(f'[{self.lang}] "{text}" -> "{th}"')
            return th
        if self.chat:
            self._pool.submit(self._chat_job, seq, text + i18n.chat_hint(self.lang))
        else:
            self._emit(seq, text, None, 'keyword')        # "ไม่เข้าใจคำสั่ง" -> แปลตอนพูด/แสดง
        return None

    # ------------------------------------------------------------------
    def _on_text(self, msg: String):
        text = msg.data.strip()
        if not text:
            return
        self.greeter.note_talk()
        with self._lock:
            self._seq += 1
            seq = self._seq
        if self.lang != 'th' and not i18n.has_thai(text):
            text = self._from_other_lang(seq, text)
            if text is None:
                return

        intent = parse_command(text, self.dance_keywords, self.parser_params)
        if intent is not None and intent['action'] == 'stop':
            self.nav_pending = None
        elif self._nav_voice(seq, text, intent):     # สร้างแผนที่ / ตรงนี้คือ... / ไปหา<จุด> / มีจุดอะไรบ้าง
            self.pending_find_until = 0.0
            return
        if intent is not None:
            if intent['action'] == 'stop':
                self.pub_stop.publish(Empty())
                self.send_nav({'op': 'cancel'})
            routed = self.object_route(intent)
            if routed:
                reply = self._emit(seq, text, intent, 'keyword', routed=routed)
            else:
                reply = self._emit(seq, text, intent, 'keyword')
            if self.chat:   # ให้ Claude รู้ว่าเพิ่งทำอะไรไป (คุยต่อเนื่องได้)
                self._pool.submit(self.chat.note_command, text, reply)
            self.pending_find_until = 0.0
            return

        # ตามหาโดยไม่บอกชื่อ: "ตามหาอันนี้" -> ดูกล้อง / "ช่วยหาหน่อย" -> ถามกลับ
        req = parse_find_request(text)
        pending = time.monotonic() < self.pending_find_until
        self.pending_find_until = 0.0
        if req == 'this':
            self._pool.submit(self._find_this_job, seq, text)
            return
        if req == 'ask':
            self._ask_what_to_find(seq, text, 'ได้เลยครับ ให้ผมตามหาอะไรครับ บอกชื่อของ หรือยกให้กล้องดูแล้วพูดว่า อันนี้ ก็ได้ครับ')
            return
        if pending:     # เพิ่งถามไปว่าหาอะไร -> "ขวดน้ำ" / "อันนี้" = ตอบคำถามนั้น
            target = find_target(normalize(text))[0]
            if target:
                self._start_find(seq, text, target, 'keyword')
                return
            if normalize(text) in ('อันนี้', 'อันนี้ครับ', 'นี่', 'นี่ไง', 'อันนี้ไง', 'สิ่งนี้', 'ชิ้นนี้', 'ตัวนี้'):
                self._pool.submit(self._find_this_job, seq, text)
                return

        # คำถามที่มีคำตอบสำเร็จรูป (ตัวตน ผู้สร้าง หลักการทำงาน เวลา) -> ตอบทันที
        if self._try_faq(seq, text, ai_available=self.chat is not None):
            return

        if self.chat:
            self._pool.submit(self._chat_job, seq, text)
            return

        if not self.use_llm:
            self._emit(seq, text, None, 'keyword')
            return

        self.get_logger().info(f'keyword ไม่ match -> LLM: "{text}"')
        self._pool.submit(self._llm_job, seq, text)

    def _chat_job(self, seq, text):
        t0 = time.monotonic()
        try:
            reply, intents = self.chat.ask(text, on_partial=lambda t: self.pub_partial.publish(String(data=t)))
        except ChatError as e:
            self.get_logger().warn(f'{self.chat_source}: {e}')
            if self._try_faq(seq, text, ai_available=False):    # เน็ตหลุด: ทักทาย/ขอบคุณ ยังตอบได้
                return
            if self.use_llm:
                self._llm_job(seq, text)
            else:
                self._emit(seq, text, None, self.chat_source, str(e))
            return
        except Exception as e:  # noqa: BLE001  ห้าม worker ตาย
            self.get_logger().error(f'chat ผิดพลาด: {e!r}')
            self._emit(seq, text, None, self.chat_source, str(e))
            return
        ms = int((time.monotonic() - t0) * 1000)
        if not intents:   # คุยอย่างเดียว: แจ้งหน้าเว็บ (executor/behavior ไม่สนใจ action "chat")
            payload = {'action': 'chat', 'id': seq, 'text': text, 'source': self.chat_source, 'label': 'คุยกับ AI',
                       'keywords': [], 'ms': ms}
            self.pub_intent.publish(String(data=json.dumps(payload, ensure_ascii=False)))
        self.pub_reply.publish(String(data=reply))
        self.get_logger().info(f'[{self.chat_source} {ms} ms] "{text}" -> {reply} | {intents}')

    def _llm_job(self, seq, text):
        try:
            intent = self.llm.parse(text)
            note = ''
        except LLMError as e:
            self.get_logger().warn(str(e))
            intent, note = None, str(e)
        with self._lock:
            stale = seq != self._seq
        if stale:
            self.get_logger().info(f'ทิ้งผล LLM ของ "{text}" (มีคำสั่งใหม่กว่า)')
            return
        if intent is not None and intent['action'] == 'stop':
            self.pub_stop.publish(Empty())
        self._emit(seq, text, intent, 'llm', note)

    def _emit(self, seq, text, intent, source, note='', routed=None, reply=None):
        payload = dict(intent) if intent else {'action': 'unknown'}
        if routed:   # ไปตำแหน่งที่จำไว้ด้วย Nav2: executor/behavior ไม่ต้องทำอะไร
            payload['action'] = 'goto_object'
        payload.update({'id': seq, 'text': text, 'source': source,
                        'label': intent_label(intent, self.dance_titles) + (' · จำตำแหน่งได้' if routed else ''),
                        'keywords': find_keywords(text, self.dance_keywords)})
        if note:
            payload['error'] = note
        self.pub_intent.publish(String(data=json.dumps(payload, ensure_ascii=False)))
        reply = routed or reply or (describe_intent(intent, self.dance_titles) if intent else NOT_UNDERSTOOD)
        self.pub_reply.publish(String(data=reply))
        self.get_logger().info(f'[{source}] "{text}" -> {payload} | {reply}')
        return reply

    # ---------------- แผนที่ / จุด / นำทาง ด้วยเสียง ----------------
    def _nav_voice(self, seq, text, kw_intent):
        """ส่ง /nav/cmd ตัวเดียวกับปุ่มบนหน้าเว็บ (nav_voice.py ตัดสิน) -> True ถ้าจัดการแล้ว"""
        act = None
        pend, self.nav_pending = self.nav_pending, None
        if pend and time.monotonic() < pend['until']:
            r = nav_voice.resolve_pending(text, pend, self.nav_state)
            if r != 'drop':
                act = r
        if act is None:
            act = nav_voice.decide(text, self.nav_state, kw_intent)
        if act is None:
            return False
        if act.cmd:
            self.send_nav(act.cmd)
        if act.pending:
            self.nav_pending = dict(act.pending, until=time.monotonic()
                                    + float(self.get_parameter('nav_confirm_timeout').value))
        self._say(seq, text, act.say, act.label)
        return True

    # ---------------- ตามหา / คำตอบสำเร็จรูป ----------------
    def _say(self, seq, text, reply, label, source='keyword'):
        """ตอบอย่างเดียว (ไม่สั่งหุ่น): แจ้งหน้าเว็บ + พูด + จดลง history ของ AI"""
        payload = {'action': 'chat', 'id': seq, 'text': text, 'source': source, 'label': label, 'keywords': []}
        self.pub_intent.publish(String(data=json.dumps(payload, ensure_ascii=False)))
        self.pub_reply.publish(String(data=reply))
        if self.chat:
            self._pool.submit(self.chat.note_command, text, reply)
        self.get_logger().info(f'[{source}] "{text}" -> {label} | {reply}')

    def _try_faq(self, seq, text, ai_available):
        if self.faq is None:
            return False
        m = self.faq.match(text, ai_available=ai_available)
        if not m:
            return False
        self._say(seq, text, m[1], f'ตอบทันที · {m[0]}', source='faq')
        return True

    def _ask_what_to_find(self, seq, text, reply):
        self.pending_find_until = time.monotonic() + float(self.get_parameter('pending_find_timeout').value)
        self._say(seq, text, reply, 'ถามว่าหาอะไร')

    def _start_find(self, seq, text, target, source, reply=None):
        intent = validate_intent({'action': 'find', 'target': target})
        routed = self.object_route(intent)    # เคยเห็นบนแผนที่ + Nav2 พร้อม -> เดินไปตรงนั้นเลย
        out = self._emit(seq, text, intent, source, routed=routed, reply=reply)
        if self.chat:
            self._pool.submit(self.chat.note_command, text, out)

    def _find_this_job(self, seq, text):
        """ "ตามหาอันนี้": ดูภาพจากกล้องตอนนี้ เลือกของที่เด่นที่สุด แล้วตามหา/เข้าหาของชนิดนั้น"""
        try:
            det = self.fresh_detections(max_age=0.8, wait=2.5)
            obj = pick_shown_object(det)
            if obj is None:
                msg = ('ตอนนี้ผมยังไม่เห็นของที่รู้จักเลยครับ ยกของให้กล้องดูใกล้ๆ อีกที หรือบอกชื่อของก็ได้ครับ'
                       if det else 'ผมยังไม่ได้ภาพจากกล้องครับ บอกชื่อของที่จะให้หาได้ไหมครับ')
                self._ask_what_to_find(seq, text, msg)
                return
            name = obj.get('th') or th_name(obj['name'])
            self._start_find(seq, text, obj['name'], 'camera',
                             reply=f'นั่นคือ{name}ครับ ผมจะไปหา{name}ให้ครับ')
        except IntentError as e:        # คลาสที่ YOLO เห็นแต่ตามหาไม่ได้ (ไม่น่าเกิด)
            self._say(seq, text, f'ผมตามหาของชิ้นนี้ไม่ได้ครับ ({e})', 'ตามหาไม่ได้')
        except Exception as e:  # noqa: BLE001  ห้าม worker ตาย
            self.get_logger().error(f'find_this ผิดพลาด: {e!r}')

    def destroy_node(self):
        self._pool.shutdown(wait=False, cancel_futures=True)
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = IntentNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
