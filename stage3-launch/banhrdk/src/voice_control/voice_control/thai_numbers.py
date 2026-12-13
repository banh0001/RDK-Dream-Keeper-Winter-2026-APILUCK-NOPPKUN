# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""แปลงตัวเลขที่เขียนเป็นคำภาษาไทย (และเลขไทย) ให้เป็นเลขอารบิก

ตัวอย่าง
    "หนึ่งเมตร"            -> "1เมตร"
    "เก้าสิบองศา"          -> "90องศา"
    "หนึ่งร้อยแปดสิบองศา" -> "180องศา"
    "ศูนย์จุดห้าเมตร"     -> "0.5เมตร"
    "หนึ่งเมตรครึ่ง"       -> "1.5เมตร"
    "ครึ่งเมตร"            -> "0.5เมตร"
    "๙๐ องศา"              -> "90 องศา"

ฟังก์ชันนี้ทำงานกับข้อความที่ "ตัดช่องว่างออกแล้ว" ได้ เพราะ ASR ภาษาไทยมักไม่เว้นวรรค
"""
import re

_THAI_DIGITS = str.maketrans('๐๑๒๓๔๕๖๗๘๙', '0123456789')

_DIGIT_WORDS = {
    'ศูนย์': 0, 'หนึ่ง': 1, 'เอ็ด': 1, 'สอง': 2, 'ยี่': 2, 'สาม': 3,
    'สี่': 4, 'ห้า': 5, 'หก': 6, 'เจ็ด': 7, 'แปด': 8, 'เก้า': 9,
}
_MULTIPLIERS = {'สิบ': 10, 'ร้อย': 100, 'พัน': 1000}

# ยาวก่อนสั้น เพื่อไม่ให้ regex จับคำสั้นก่อน
_WORD_ALT = '|'.join(sorted(list(_DIGIT_WORDS) + list(_MULTIPLIERS), key=len, reverse=True))
_PLAIN_DIGIT_ALT = '|'.join(sorted(
    [w for w in _DIGIT_WORDS if w not in ('ยี่', 'เอ็ด')], key=len, reverse=True))

_NUMBER_RE = re.compile(
    rf'(?:{_WORD_ALT})+(?:จุด(?:{_PLAIN_DIGIT_ALT})+)?')
_TOKEN_RE = re.compile(rf'{_WORD_ALT}')

# "1เมตรครึ่ง" -> 1.5 เมตร / "ครึ่งเมตร" -> 0.5 เมตร / "1รอบครึ่ง" -> 1.5 รอบ
_UNIT_WORDS = r'(เมตร|ม\.|เซนติเมตร|เซนต์|เซน|ซม\.?|องศา|รอบ|วินาที)'
_N_UNIT_HALF_RE = re.compile(rf'(\d+(?:\.\d+)?)\s*{_UNIT_WORDS}ครึ่ง')
_HALF_UNIT_RE = re.compile(rf'(?<![\d.])ครึ่ง\s*{_UNIT_WORDS}')


def _words_to_int(text: str) -> int:
    tokens = _TOKEN_RE.findall(text)
    total = 0
    current = None
    for tok in tokens:
        if tok in _DIGIT_WORDS:
            d = _DIGIT_WORDS[tok]
            # "หนึ่งสอง" (อ่านทีละหลัก) -> 12
            current = d if current is None else current * 10 + d
        else:
            mult = _MULTIPLIERS[tok]
            total += (1 if current is None else current) * mult
            current = None
    if current is not None:
        total += current
    return total


def _replace_number(match: re.Match) -> str:
    s = match.group(0)
    if 'จุด' in s:
        int_part, dec_part = s.split('จุด', 1)
        decimals = ''.join(str(_DIGIT_WORDS[t]) for t in _TOKEN_RE.findall(dec_part))
        return f'{_words_to_int(int_part)}.{decimals}'
    return str(_words_to_int(s))


def convert_thai_numbers(text: str) -> str:
    """แทนที่ตัวเลขภาษาไทยทุกรูปแบบในข้อความด้วยเลขอารบิก"""
    text = text.translate(_THAI_DIGITS)
    text = _NUMBER_RE.sub(_replace_number, text)
    text = _N_UNIT_HALF_RE.sub(lambda m: f'{float(m.group(1)) + 0.5:g}{m.group(2)}', text)
    text = _HALF_UNIT_RE.sub(lambda m: f'0.5{m.group(1)}', text)
    return text


# ---------------------------------------------------------------------------
# ทิศกลับ: เลขอารบิก -> คำอ่านภาษาไทย (ให้ TTS อ่านได้ เช่น "90" -> "เก้าสิบ")
# ---------------------------------------------------------------------------
_READ_DIGITS = ['ศูนย์', 'หนึ่ง', 'สอง', 'สาม', 'สี่', 'ห้า', 'หก', 'เจ็ด', 'แปด', 'เก้า']
_READ_PLACES = ['', 'สิบ', 'ร้อย', 'พัน', 'หมื่น', 'แสน']


def _int_to_thai(n: int) -> str:
    if n == 0:
        return 'ศูนย์'
    if n >= 1_000_000:
        return _int_to_thai(n // 1_000_000) + 'ล้าน' + (_int_to_thai(n % 1_000_000) if n % 1_000_000 else '')
    digits = str(n)
    out = []
    length = len(digits)
    for i, ch in enumerate(digits):
        d = int(ch)
        place = length - i - 1
        if d == 0:
            continue
        if place == 1 and d == 1:
            out.append('สิบ')
        elif place == 1 and d == 2:
            out.append('ยี่สิบ')
        elif place == 0 and d == 1 and length > 1:
            out.append('เอ็ด')
        else:
            out.append(_READ_DIGITS[d] + _READ_PLACES[place])
    return ''.join(out)


def number_to_thai(text: str) -> str:
    """"1.5" -> "หนึ่งจุดห้า", "-90" -> "ลบเก้าสิบ\""""
    neg = text.startswith('-')
    text = text.lstrip('-+')
    if '.' in text:
        int_part, dec_part = text.split('.', 1)
        word = _int_to_thai(int(int_part or '0')) + 'จุด' + ''.join(
            _READ_DIGITS[int(c)] for c in dec_part if c.isdigit())
    else:
        word = _int_to_thai(int(text))
    return ('ลบ' if neg else '') + word


def spell_numbers_thai(text: str) -> str:
    """แทนเลขอารบิกทุกตัวในประโยคด้วยคำอ่านภาษาไทย"""
    return re.sub(r'-?\d+(?:\.\d+)?', lambda m: number_to_thai(m.group(0)), text)
