# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""แปลงชื่อวัตถุภาษาไทย (ที่คนพูดจริง) -> ชื่อคลาส COCO ที่ YOLO รู้จัก"""
import re

from .coco_th import COCO_TH

# คำพ้อง/คำพูดทั่วไป -> คลาส COCO (เพิ่มได้)
SYNONYMS = {
    'person': ['คน', 'ผู้คน', 'มนุษย์', 'ผู้ชาย', 'ผู้หญิง', 'เด็ก', 'person', 'human'],   # ไม่ใส่ ฉัน/ผม (เป็นสรรพนามในประโยคทั่วไป)
    'bottle': ['ขวด', 'ขวดน้ำ', 'bottle'],
    'cup': ['แก้ว', 'แก้วน้ำ', 'แก้วกาแฟ', 'ถ้วย', 'แก้วน้ำ', 'cup', 'mug'],
    'chair': ['เก้าอี้', 'chair'],
    'dining table': ['โต๊ะ', 'โต๊ะกินข้าว', 'table'],
    'laptop': ['โน้ตบุ๊ก', 'โน๊ตบุ๊ค', 'โน้ตบุ๊ค', 'แล็ปท็อป', 'แลปท็อป', 'คอม', 'คอมพิวเตอร์', 'laptop'],
    'cell phone': ['มือถือ', 'โทรศัพท์', 'สมาร์ทโฟน', 'phone'],
    'backpack': ['กระเป๋าเป้', 'backpack'],   # ไม่ใส่ 'เป้' (ชนกับ 'เป้าหมาย')
    'handbag': ['กระเป๋าถือ', 'กระเป๋า', 'handbag', 'bag'],
    'dog': ['สุนัข', 'หมา', 'dog'],
    'cat': ['แมว', 'cat'],
    'book': ['หนังสือ', 'book'],
    'tv': ['ทีวี', 'โทรทัศน์', 'จอทีวี', 'tv'],   # ไม่ใส่ 'จอ' (อยู่ในคำว่า 'เจอ')
    'keyboard': ['คีย์บอร์ด', 'แป้นพิมพ์', 'keyboard'],
    'mouse': ['เมาส์', 'mouse'],
    'potted plant': ['ต้นไม้', 'กระถาง', 'กระถางต้นไม้', 'plant'],
    'sports ball': ['ลูกบอล', 'บอล', 'ball'],
    'umbrella': ['ร่ม', 'umbrella'],
    'teddy bear': ['ตุ๊กตา', 'ตุ๊กตาหมี', 'teddy'],
    'clock': ['นาฬิกา', 'clock'],
    'scissors': ['กรรไกร', 'scissors'],
    'bowl': ['ชาม', 'bowl'],
    'couch': ['โซฟา', 'couch', 'sofa'],
    'bed': ['เตียง', 'bed'],
    'refrigerator': ['ตู้เย็น', 'fridge'],
    'car': ['รถยนต์', 'รถเก๋ง', 'car'],
    'bicycle': ['จักรยาน', 'bike'],
    'motorcycle': ['มอเตอร์ไซค์', 'มอไซค์', 'motorbike'],
}

# รวมชื่อไทยหลักจาก COCO_TH ด้วย
for _en, _th in COCO_TH.items():
    SYNONYMS.setdefault(_en, [])
    if _th not in SYNONYMS[_en]:
        SYNONYMS[_en].append(_th)
    if _en not in SYNONYMS[_en]:
        SYNONYMS[_en].append(_en)

# คำยาวก่อน (เช่น "ขวดน้ำ" ก่อน "ขวด", "กระเป๋าเป้" ก่อน "กระเป๋า")
_WORDS = sorted(((w.replace(' ', ''), en) for en, ws in SYNONYMS.items() for w in ws),
                key=lambda x: len(x[0]), reverse=True)

COCO_NAMES = set(COCO_TH)


def find_target(compact_text: str):
    """หาชื่อวัตถุในข้อความ (ตัดช่องว่างแล้ว) -> (ชื่อ COCO, คำที่พบ) หรือ (None, None)"""
    for w, en in _WORDS:
        if w and w in compact_text:
            return en, w
    return None, None


def th_name(en: str) -> str:
    return COCO_TH.get(en, en)


_SPACE = re.compile(r'\s+')


def normalize_target(value):
    """ค่า target จาก LLM อาจเป็นไทยหรืออังกฤษ -> ชื่อ COCO หรือ None"""
    if not value:
        return None
    v = _SPACE.sub(' ', str(value).strip().lower())
    if v in COCO_NAMES:
        return v
    en, _ = find_target(v.replace(' ', ''))
    return en
