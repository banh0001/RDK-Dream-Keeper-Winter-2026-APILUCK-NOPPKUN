# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""คำตอบสำเร็จรูป (config/faq.yaml) — ตอบทันทีโดยไม่ต้องเรียก AI (ฟังก์ชันล้วน ไม่พึ่ง ROS -> เทสได้)

- ข้อที่ always=true (ตัวตน ผู้สร้าง หลักการทำงาน) ตอบจากไฟล์เสมอ: เร็ว ไม่เปลือง API และไม่ให้ AI แต่งข้อเท็จจริงเอง
- ข้อที่ always=false (ทักทาย ขอบคุณ ฯลฯ) ใช้เฉพาะตอนไม่มี AI / AI ต่อไม่ได้
- เวลา/วันที่ คำนวณสด
"""
import os
import random
import re
import time

import yaml

from .config_utils import package_share

_PUNCT_RE = re.compile(r'[\s,!"“”()\[\]]+')

TIME_RE = re.compile(r'กี่โมง|เวลา(?:เท่าไ[หร]|อะไร)|whattime|ตอนนี้เวลา')
DATE_RE = re.compile(r'วันนี้วัน(?:อะไร|ไหน|ที่)|วันที่เท่าไ[หร]|วันนี้(?:วันที่)?เท่าไ[หร]|whatday|whatdate')
# ประโยคยาว/ซับซ้อนให้ AI ตอบ (FAQ ตอบได้แค่คำถามสั้นตรงๆ)
MAX_LEN = 60

DAYS_TH = ['จันทร์', 'อังคาร', 'พุธ', 'พฤหัสบดี', 'ศุกร์', 'เสาร์', 'อาทิตย์']
MONTHS_TH = ['มกราคม', 'กุมภาพันธ์', 'มีนาคม', 'เมษายน', 'พฤษภาคม', 'มิถุนายน', 'กรกฎาคม', 'สิงหาคม',
             'กันยายน', 'ตุลาคม', 'พฤศจิกายน', 'ธันวาคม']


def normalize(text):
    return _PUNCT_RE.sub('', (text or '').lower())


def time_text(t=None):
    t = time.localtime(t)
    if t.tm_min == 0:
        return f'ตอนนี้ {t.tm_hour} นาฬิกาตรงครับ'
    return f'ตอนนี้ {t.tm_hour} นาฬิกา {t.tm_min} นาทีครับ'


def date_text(t=None):
    t = time.localtime(t)
    return f'วันนี้วัน{DAYS_TH[t.tm_wday]}ที่ {t.tm_mday} {MONTHS_TH[t.tm_mon - 1]} {t.tm_year + 543} ครับ'


class RobotFAQ:
    def __init__(self, entries, name='ลูลู่', creator='บรูซ', rng=None):
        self.name, self.creator = name, creator
        self.rng = rng or random.Random()
        self.entries = []
        for e in entries or []:
            pats = [re.compile(p, re.I) for p in e.get('patterns', [])]
            ans = e.get('answer') or []
            ans = [ans] if isinstance(ans, str) else list(ans)
            if pats and ans:
                self.entries.append({'id': e.get('id', ''), 'always': bool(e.get('always', True)),
                                     'patterns': pats, 'answers': ans})

    @classmethod
    def load(cls, path='', name='ลูลู่', creator=''):
        path = os.path.expanduser(path or package_share('config/faq.yaml'))
        with open(path, encoding='utf-8') as f:
            data = yaml.safe_load(f) or {}
        return cls(data.get('faq', []), name=name, creator=creator or data.get('creator') or 'ผู้สร้าง')

    def match(self, text, ai_available=True, now=None):
        """คืน (id, คำตอบ) หรือ None"""
        c = normalize(text)
        if not c or len(c) > MAX_LEN:
            return None
        if TIME_RE.search(c):
            return 'time', time_text(now)
        if DATE_RE.search(c):
            return 'date', date_text(now)
        for e in self.entries:
            if not e['always'] and ai_available:
                continue
            if any(p.search(c) for p in e['patterns']):
                ans = self.rng.choice(e['answers'])
                return e['id'], ans.replace('{name}', self.name).replace('{creator}', self.creator)
        return None

    def answer(self, text, ai_available=True, now=None):
        m = self.match(text, ai_available, now)
        return m[1] if m else None
