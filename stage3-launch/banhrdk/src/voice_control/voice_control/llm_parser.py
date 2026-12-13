# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""ชั้นที่ 2: ใช้ LLM (Ollama, ค่าเริ่มต้น qwen3:4b) แปลงประโยคที่ keyword ไม่ match เป็น intent JSON

- ใช้ format: "json" + think: false + temperature 0
- ให้ตอบ JSON สั้นที่สุด (ไม่ใส่ key ที่เป็น null) เพราะบน CPU การ generate คือส่วนที่ช้า (~5 token/s)
- timeout ตาม parameter (ค่าเริ่มต้น 5 วินาที)
- ผลลัพธ์ต้องผ่าน validate_intent ก่อนใช้เสมอ
"""
import json

import requests

from .intent_schema import IntentError, validate_intent

SYSTEM_PROMPT = """คุณคือตัวแปลคำสั่งเสียงภาษาไทยสำหรับหุ่นยนต์ล้อแมคคานัม (เคลื่อนที่ได้ทุกทิศ)
แปลงคำสั่งของผู้ใช้เป็น JSON object เดียว ตาม schema นี้เท่านั้น ห้ามมีข้อความอื่น:

{"action": "move|strafe|diagonal|rotate|dance|stop|follow|find|unknown",
 "dir": string หรือ null,
 "dist": ระยะทางเป็นเมตร (number) หรือ null,
 "angle": มุมเป็นองศา (number) หรือ null,
 "speed": ความเร็ว m/s สำหรับเคลื่อนที่ หรือ rad/s สำหรับหมุน (number) หรือ null,
 "name": ชื่อท่าเต้น หรือ null,
 "target": ชื่อวัตถุภาษาอังกฤษตามคลาส COCO เช่น "person", "bottle", "cup", "chair" หรือ null}

กติกา:
- move: เดินหน้า/ถอยหลัง  dir = "forward" | "backward"  ใช้ dist
- strafe: เลื่อนด้านข้างโดยไม่หมุน  dir = "left" | "right"  ใช้ dist
- diagonal: เฉียง  dir = "forward_left" | "forward_right" | "backward_left" | "backward_right"  ใช้ dist
- rotate: หมุนอยู่กับที่  dir = "left" (ทวนเข็ม) | "right" (ตามเข็ม)  ใช้ angle (หมุนรอบตัว = 360)
- dance: ท่าเต้น name ต้องเป็นหนึ่งใน: {dance_names}
- follow: เดินตามคน/วัตถุ target (ค่าเริ่มต้น "person") เช่น "เดินตามฉันหน่อย"
- find: ค้นหาวัตถุ target แล้วเข้าไปใกล้ เช่น "ช่วยหาขวดน้ำให้หน่อย" -> target "bottle"
- stop: หยุด
- unknown: ไม่ใช่คำสั่งเคลื่อนที่ หรือไม่แน่ใจ
- แปลงหน่วย: เซนติเมตร -> เมตร, "รอบ" -> 360 องศา
- ตอบ JSON บรรทัดเดียว ใส่เฉพาะ key ที่มีค่า ห้ามใส่ key ที่เป็น null (ยิ่งสั้นยิ่งเร็ว)
- ถ้าไม่ระบุระยะหรือมุม ไม่ต้องใส่ key นั้น

ตัวอย่าง:
"ขยับไปข้างหน้าอีกนิด" -> {"action":"move","dir":"forward","dist":0.2}
"ช่วยหันไปทางขวาหน่อย" -> {"action":"rotate","dir":"right","angle":90}
"เคลื่อนไปทางซ้ายแบบไม่ต้องหันตัว 70 เซน" -> {"action":"strafe","dir":"left","dist":0.7}
"โชว์อะไรสนุกๆ หน่อย" -> {"action":"dance","name":"dance"}
"มาทางนี้ ตามมาเลย" -> {"action":"follow","target":"person"}
"แก้วกาแฟอยู่ไหน ไปดูหน่อย" -> {"action":"find","target":"cup"}
"วันนี้กินอะไรดี" -> {"action":"unknown"}
"""


class LLMError(RuntimeError):
    pass


class OllamaIntentParser:
    def __init__(self, url='http://localhost:11434', model='qwen3:4b', timeout=5.0,
                 dance_names=('dance',), defaults=None, keep_alive='30m'):
        self.url = url.rstrip('/')
        self.model = model
        self.timeout = float(timeout)
        self.dance_names = set(dance_names)
        self.defaults = defaults or {}
        self.keep_alive = keep_alive
        self.system_prompt = SYSTEM_PROMPT.replace(
            '{dance_names}', ', '.join(sorted(self.dance_names)))
        self._session = requests.Session()

    def _chat(self, text, timeout):
        body = {
            'model': self.model,
            'messages': [
                {'role': 'system', 'content': self.system_prompt},
                {'role': 'user', 'content': text},
            ],
            'format': 'json',
            'stream': False,
            'think': False,
            'keep_alive': self.keep_alive,
            'options': {'temperature': 0, 'num_predict': 64},
        }
        try:
            r = self._session.post(f'{self.url}/api/chat', json=body, timeout=timeout)
        except requests.Timeout:
            raise LLMError(f'LLM timeout ({timeout:g} s)') from None
        except requests.RequestException as e:
            raise LLMError(f'ติดต่อ Ollama ไม่ได้: {e}') from None
        if r.status_code != 200:
            raise LLMError(f'Ollama HTTP {r.status_code}: {r.text[:200]}')
        try:
            return r.json()['message']['content']
        except (ValueError, KeyError, TypeError):
            raise LLMError('รูปแบบคำตอบจาก Ollama ไม่ถูกต้อง') from None

    def warmup(self, timeout=120.0):
        """โหลดโมเดลเข้าหน่วยความจำ (ครั้งแรกบน CPU อาจใช้เวลานาน)"""
        self._chat('หยุด', timeout)

    def parse(self, text):
        """คืน intent dict ที่ผ่านการ validate แล้ว หรือ None (= ไม่เข้าใจ/ไม่ใช่คำสั่ง)

        raise LLMError เมื่อติดต่อ LLM ไม่ได้ / timeout
        """
        content = self._chat(text, self.timeout)
        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            return None
        if not isinstance(data, dict) or data.get('action') == 'unknown':
            return None
        try:
            return validate_intent(data, dance_names=self.dance_names, defaults=self.defaults)
        except IntentError:
            return None
