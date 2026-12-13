# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""หลายภาษา (ไทย / English / 中文) แบบไม่เขียน logic ซ้ำ

ภาษาเลือกจากหน้าเว็บ -> /voice/lang ('th' | 'en' | 'zh')

  to_thai(text, lang)  ประโยคคำสั่งอังกฤษ/จีน -> ประโยคไทยมาตรฐาน ที่ keyword_parser / nav_voice เดิมเข้าใจ
                       ("go to kitchen" -> "ไปที่kitchen", "停" -> "หยุด")  None = ไม่ใช่คำสั่ง (ให้ AI คุย)
  reply(text, lang)    คำตอบภาษาไทยของระบบ -> ภาษาที่เลือก (ตารางแปลข้างล่าง; ไม่รู้จัก = คืนตามเดิม)
  chat_hint(lang)      ต่อท้ายข้อความที่ส่งให้ AI ให้ตอบเป็นภาษานั้น
  tts_lang(text)       ภาษาเสียงพูดจากตัวอักษรในข้อความ (ไทย -> th, จีน -> zh-CN, อื่นๆ -> en)

"หยุด" ทุกภาษาเป็น keyword เสมอ (ไม่ผ่าน AI)
"""
import re

from .coco_th import COCO_TH

LANGS = ('th', 'en', 'zh')
LANG_NAMES = {'th': 'ไทย', 'en': 'English', 'zh': '中文'}

_THAI = re.compile(r'[฀-๿]')
_CJK = re.compile(r'[㐀-鿿]')


def norm_lang(lang):
    lang = (lang or 'th').strip().lower()[:2]
    return lang if lang in LANGS else 'th'


def has_thai(text):
    return bool(_THAI.search(text or ''))


def tts_lang(text):
    if _THAI.search(text or ''):
        return 'th'
    if _CJK.search(text or ''):
        return 'zh-CN'
    return 'en'


def chat_hint(lang):
    return {'en': '\n\n[Reply in English only, short and friendly.]',
            'zh': '\n\n[请只用简体中文简短回答。]'}.get(norm_lang(lang), '')


# ------------------------------------------------------------------ ตัวเลข
_EN_NUM = {'zero': 0, 'one': 1, 'a': 1, 'an': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6,
           'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'half': 0.5, 'a half': 0.5, 'half a': 0.5,
           'fifteen': 15, 'twenty': 20, 'thirty': 30, 'forty': 40, 'forty five': 45, 'forty-five': 45,
           'sixty': 60, 'ninety': 90, 'one hundred eighty': 180, 'a hundred and eighty': 180}
_ZH_DIGIT = {'零': 0, '〇': 0, '一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}


def zh_number(s):
    """'一' '两' '十五' '九十' '一百八十' '零点五' '半' '1.5' -> float หรือ None"""
    s = (s or '').strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        pass
    if s == '半':
        return 0.5
    if s.endswith('半'):
        base = zh_number(s[:-1])
        return None if base is None else base + 0.5
    if '点' in s:
        a, b = s.split('点', 1)
        ia = zh_number(a) if a else 0
        if ia is None or not b or any(c not in _ZH_DIGIT for c in b):
            return None
        return ia + float('0.' + ''.join(str(_ZH_DIGIT[c]) for c in b))
    total, cur = 0, 0
    for c in s:
        if c in _ZH_DIGIT:
            cur = _ZH_DIGIT[c]
        elif c == '十':
            total += (cur or 1) * 10
            cur = 0
        elif c == '百':
            total += (cur or 1) * 100
            cur = 0
        else:
            return None
    return float(total + cur)


def _fmt(v):
    return f'{v:g}'


# ------------------------------------------------------------------ ชื่อวัตถุ
ZH_OBJECTS = {   # คำจีนที่คนใช้บ่อย -> ชื่อคลาส COCO
    '人': 'person', '瓶子': 'bottle', '水瓶': 'bottle', '瓶': 'bottle', '杯子': 'cup', '水杯': 'cup', '杯': 'cup',
    '椅子': 'chair', '桌子': 'dining table', '餐桌': 'dining table', '沙发': 'couch', '床': 'bed',
    '手机': 'cell phone', '电话': 'cell phone', '书': 'book', '猫': 'cat', '狗': 'dog', '笔记本电脑': 'laptop',
    '电脑': 'laptop', '键盘': 'keyboard', '鼠标': 'mouse', '背包': 'backpack', '书包': 'backpack', '雨伞': 'umbrella',
    '伞': 'umbrella', '球': 'sports ball', '香蕉': 'banana', '苹果': 'apple', '橙子': 'orange', '电视': 'tv',
    '钟': 'clock', '时钟': 'clock', '遥控器': 'remote', '碗': 'bowl', '剪刀': 'scissors', '泰迪熊': 'teddy bear',
    '玩具熊': 'teddy bear', '盆栽': 'potted plant', '植物': 'potted plant', '冰箱': 'refrigerator', '花瓶': 'vase',
    '牙刷': 'toothbrush', '勺子': 'spoon', '叉子': 'fork', '刀': 'knife', '包': 'handbag', '手提包': 'handbag',
    '行李箱': 'suitcase', '自行车': 'bicycle', '汽车': 'car', '车': 'car', '鸟': 'bird',
}
_ZH_OBJ_KEYS = sorted(ZH_OBJECTS, key=len, reverse=True)
_ZH_OF = {}
for _zh, _en in ZH_OBJECTS.items():
    _ZH_OF.setdefault(_en, _zh)
_TH2EN = {th: en for en, th in COCO_TH.items()}
_EN_OBJ_ALIASES = {'table': 'dining table', 'phone': 'cell phone', 'mobile': 'cell phone', 'sofa': 'couch',
                   'ball': 'sports ball', 'bag': 'handbag', 'plant': 'potted plant', 'tv': 'tv',
                   'television': 'tv', 'fridge': 'refrigerator', 'computer': 'laptop', 'notebook': 'laptop',
                   'people': 'person', 'man': 'person', 'woman': 'person', 'someone': 'person', 'glass': 'cup',
                   'mug': 'cup', 'teddy': 'teddy bear'}


def en_object(word):
    w = (word or '').strip().lower()
    w = re.sub(r'^(?:the|a|an|my|your|some)\s+', '', w)
    known = lambda x: x in COCO_TH or x in _EN_OBJ_ALIASES  # noqa: E731
    if not known(w):                                      # พหูพจน์: bottles, glasses
        if w.endswith('es') and known(w[:-2]):
            w = w[:-2]
        elif w.endswith('s') and known(w[:-1]):
            w = w[:-1]
    if w in COCO_TH:
        return w
    return _EN_OBJ_ALIASES.get(w)


def zh_object(text):
    for k in _ZH_OBJ_KEYS:
        if k in text:
            return ZH_OBJECTS[k]
    return None


def obj_name(th_name, lang):
    """ชื่อวัตถุภาษาไทยในคำตอบ -> ภาษาที่เลือก (ชื่อจุดที่ผู้ใช้ตั้งเอง -> คืนตามเดิม)"""
    en = _TH2EN.get(th_name)
    if en is None:
        return th_name
    if lang == 'zh':
        return _ZH_OF.get(en, en)
    return en


# ------------------------------------------------------------------ English -> ไทย
_EN_PUNCT = re.compile(r'[^\w\s\.\-\']+')
_EN_LEAD = re.compile(r'^(?:(?:hey|hi|ok|okay|please|lulu|robot|can you|could you|would you|will you|'
                      r'i want you to|i need you to|let\'?s|now|just)\s+)+')
_EN_TAIL = re.compile(r'(?:\s+(?:please|now|for me|thanks|thank you|lulu|right now))+$')
_EN_NAME = r'(?:the\s+|a\s+|my\s+|our\s+)?(?P<name>[\w\- ]{1,40}?)'
_EN_DIST = (r'(?:\s+(?P<n>\d+(?:\.\d+)?|' + '|'.join(sorted((re.escape(k) for k in _EN_NUM), key=len, reverse=True))
            + r')\s*(?P<u>m|meters?|metres?|cm|centimeters?|centimetres?|degrees?|deg|steps?)?)?')
_EN_DIR = {'forward': 'เดินหน้า', 'forwards': 'เดินหน้า', 'ahead': 'เดินหน้า', 'straight': 'เดินหน้า',
           'backward': 'ถอยหลัง', 'backwards': 'ถอยหลัง', 'back': 'ถอยหลัง', 'reverse': 'ถอยหลัง'}


def _en_num(m):
    n = m.group('n') if m else None
    if not n:
        return None
    v = _EN_NUM.get(n)
    if v is None:
        v = float(n)
    u = (m.group('u') or '').lower()
    if u.startswith('c'):
        v = v / 100.0
    return v


def _with_dist(th, m, unit='เมตร'):
    v = _en_num(m)
    return f'{th} {_fmt(v)} {unit}' if v is not None else th


def _en_to_thai(t):
    t = _EN_PUNCT.sub(' ', t.lower())
    t = re.sub(r'(?<!\d)\.|\.(?!\d)', ' ', t)             # จุดท้ายประโยค (เก็บทศนิยม 1.5 ไว้)
    t = re.sub(r'\s+', ' ', t).strip()
    for _ in range(2):
        t = _EN_LEAD.sub('', t)
        t = _EN_TAIL.sub('', t)
    t = t.strip(' .')
    if not t:
        return None
    # หยุด: ที่ไหนในประโยคก็ได้
    if re.search(r'\b(?:stop|halt|freeze|emergency)\b', t) or re.fullmatch(r"(?:cancel|abort|don'?t move|"
                                                                            r'wait|enough|never mind)', t):
        return 'หยุด'
    if re.fullmatch(r'(?:(?:yes|yeah|yep|yup|sure|ok|okay|alright|correct|right)\s*)+(?:please|do it|go ahead)?|'
                    r'confirm|of course|do it|go ahead|that\'?s right|affirmative|overwrite(?: it)?|replace it', t):
        return 'ใช่'
    if re.fullmatch(r'(?:no|nope|nah|no thanks|don\'?t|do not|negative|cancel that|not that|wrong)', t):
        return 'ไม่'
    if re.fullmatch(r'(?:start |begin |make |create |build |draw )?(?:a |the |new |a new )?map(?:ping)?(?: mode)?'
                    r'|(?:start|begin) (?:making|creating|building) (?:a |the )?(?:new )?map', t):
        return 'สร้างแผนที่'
    m = re.fullmatch(r'save (?:the |this )?map(?: (?:as|named|called|with the name|with name))?(?: (?P<name>.+))?', t)
    if m:
        return 'บันทึกแผนที่' + ('ชื่อ' + m.group('name') if m.group('name') else '')
    m = re.fullmatch(r'(?:this is|here is|this place is|this spot is|this point is|here\'?s|call this|name this|'
                     r'(?:mark|save|remember|label|tag) (?:this spot|this place|this point|this location|this|here|'
                     r'the current (?:spot|position|location))(?: as| is)?|'
                     r'(?:mark|save|remember) (?:this )?(?:spot|place|point|location|position) as)\s+' + _EN_NAME, t)
    if m:
        return 'ตรงนี้คือ' + m.group('name').strip()
    if re.search(r'\b(?:what|which) (?:places|points|spots|waypoints|locations|destinations)\b|'
                 r'\blist (?:the |all )?(?:places|points|spots|waypoints|locations)\b|'
                 r'\bwhere can (?:you|we|i) go\b|\b(?:places|waypoints) (?:do you|have you)', t):
        return 'มีจุดอะไรบ้าง'
    # ขยับ
    m = re.fullmatch(r'(?:turn|rotate|spin) around|spin|do a (?:full )?(?:turn|spin|circle)|(?:turn|spin) 360(?: degrees?)?', t)
    if m:
        return 'หมุนรอบตัว'
    m = re.fullmatch(r'(?:turn|rotate)(?: to the| to)? (?P<d>left|right)' + _EN_DIST, t) or \
        re.fullmatch(r'(?:turn|rotate)' + _EN_DIST + r'(?: to the| to)? (?P<d>left|right)', t)
    if m:
        return _with_dist('หมุน' + ('ซ้าย' if m.group('d') == 'left' else 'ขวา'), m, 'องศา')
    m = re.fullmatch(r'(?:move|go|slide|strafe|shift|step|drive)?\s*(?:to the |to |sideways )?(?P<d>left|right)'
                     + _EN_DIST + r'(?: sideways)?', t) or \
        re.fullmatch(r'(?:slide|strafe|shift|step)' + _EN_DIST + r' (?:to the )?(?P<d>left|right)', t)
    if m:
        return _with_dist('สไลด์' + ('ซ้าย' if m.group('d') == 'left' else 'ขวา'), m)
    m = re.fullmatch(r'(?:move|go|drive|walk|run)?\s*(?:diagonally )?(?P<f>forward|backward|back)[ \-]?'
                     r'(?:and )?(?:to the )?(?P<d>left|right)(?: diagonally)?' + _EN_DIST, t)
    if m:
        fb = 'หน้า' if m.group('f') == 'forward' else 'หลัง'
        return _with_dist(f'เฉียง{fb}{"ซ้าย" if m.group("d") == "left" else "ขวา"}', m)
    m = re.fullmatch(r'(?:move|go|drive|walk|run|come)?\s*(?P<d>forwards?|ahead|straight|backwards?|back|reverse)'
                     r'(?: up)?' + _EN_DIST, t) or \
        re.fullmatch(r'(?:move|go|drive|walk|run)' + _EN_DIST + r' (?P<d>forwards?|ahead|backwards?|back)', t)
    if m:
        return _with_dist(_EN_DIR[m.group('d')], m)
    if re.fullmatch(r'(?:back up|reverse)', t):
        return 'ถอยหลัง'
    if re.fullmatch(r'(?:follow|come with|come after) (?:me|us)|follow|come here|come to me', t):
        return 'ตามฉัน'
    m = re.fullmatch(r'follow (?:the |that |this )?(?P<o>[\w ]+)', t)
    if m and en_object(m.group('o')):
        return 'ตาม' + en_object(m.group('o'))
    if re.fullmatch(r'(?:dance|do a dance|show me (?:a |your )?dance|let\'?s dance|dance for me)', t):
        return 'เต้น'
    # ตามหาวัตถุ
    m = re.fullmatch(r'(?:find|look for|search for|search|locate|where is|where\'?s|where are|go find|go get|'
                     r'bring me|fetch)\s+(?P<o>.+)', t)
    if m:
        o = en_object(m.group('o'))
        if o:
            return 'ไปหา' + o
        return 'ไปที่' + re.sub(r'^(?:the|a|my|our)\s+', '', m.group('o'))
    # ไปที่จุด
    m = re.fullmatch(r'(?:go|navigate|head|drive|walk|move|take me|bring me|lead me|come|return|go back)'
                     r'(?: back)?(?: over)? to(?:wards)?\s+' + _EN_NAME, t)
    if m:
        return 'ไปที่' + m.group('name').strip()
    return None


# ------------------------------------------------------------------ 中文 -> ไทย
_T2S = str.maketrans('這裡裏圖記標轉後進著帶導個點邊嗎麼兩開為對確別動張書機腦貓鐘傘視發蘋隻尋來間廳臥廚門號樓頭沒說請幫儲存處準現檢查覽單畫圈齊轉遠過離則還讓',
                     '这里里图记标转后进着带导个点边吗么两开为对确别动张书机脑猫钟伞视发苹只寻来间厅卧厨门号楼头没说请帮储存处准现检查览单画圈齐转远过离则还让')
_ZH_PUNCT = re.compile(r'[\s，。！？、；：“”‘’「」…,\.!\?;:"\'~～]+')
_ZH_LEAD = re.compile(r'^(?:嘿|喂|露露|机器人|小车|请你|请|麻烦你|麻烦|能不能|你能|现在)+')
_ZH_TAIL = re.compile(r'(?:吧|吗|呢|啊|呀|一下|好吗|好不好|可以吗|谢谢|了)+$')
_ZH_NUM = r'(?P<n>[\d\.]+|[零〇一二两三四五六七八九十百点半]+)?'
_ZH_UNIT = r'(?P<u>米|公尺|厘米|公分|度)?'


def _zh_with(th, m, unit='เมตร'):
    v = zh_number(m.group('n')) if m.group('n') else None
    if v is not None and (m.group('u') or '') in ('厘米', '公分'):
        v /= 100.0
    return f'{th} {_fmt(v)} {unit}' if v is not None else th


def _zh_to_thai(t):
    t = _ZH_PUNCT.sub('', t.translate(_T2S))
    for _ in range(2):
        t = _ZH_LEAD.sub('', t)
        t = _ZH_TAIL.sub('', t)
    if not t:
        return None
    if re.search(r'停|别动|不要动|别走|紧急|刹车', t) or re.fullmatch(r'取消|算了|够了|等一下|等等', t):
        return 'หยุด'
    if re.fullmatch(r'是|是的|对|对的|对啊|好|好的|行|可以|确定|没错|嗯|覆盖|要|继续|去吧|好啊', t):
        return 'ใช่'
    if re.fullmatch(r'不|不是|不要|不用|不对|否|别|不覆盖|错了', t):
        return 'ไม่'
    if re.fullmatch(r'(?:开始)?(?:建|创建|建立|做|画|制作|扫描)(?:一张|一个|个|新的|新)?地图(?:模式)?|开始建图|建图|地图模式', t):
        return 'สร้างแผนที่'
    m = re.fullmatch(r'(?:保存|储存|存)(?:这张|这个)?地图(?:为|叫做|叫|名为|名字叫|命名为|成)?(?P<name>.*)', t)
    if m:
        return 'บันทึกแผนที่' + ('ชื่อ' + m.group('name') if m.group('name') else '')
    m = re.fullmatch(r'(?:这里|这儿|这边|这个地方|这个位置|此处)(?:是|叫|叫做|就是)(?P<name>.+)', t) or \
        re.fullmatch(r'(?:把)?(?:这里|这儿|这个地方|这个位置|当前位置)(?:记|标记|保存|记录|命名|设)(?:为|成|作|叫)(?P<name>.+)', t) or \
        re.fullmatch(r'(?:记住|记下|标记|保存)(?:这里|这儿|这个地方|这个位置|这个点|当前位置)(?:是|为|叫|叫做)?(?P<name>.+)', t)
    if m:
        return 'ตรงนี้คือ' + m.group('name')
    if re.search(r'(?:有|保存了|记了|记住了)(?:哪些|什么|几个)(?:地方|点|位置|地点)|(?:能|可以)去哪|去哪(?:些|里|儿)(?:地方)?(?:呢)?$|'
                 r'(?:地点|位置|地方)(?:列表|有哪些)', t):
        return 'มีจุดอะไรบ้าง'
    if re.fullmatch(r'转(?:一)?圈|原地转(?:一)?圈|转一周|转360度', t):
        return 'หมุนรอบตัว'
    m = re.fullmatch(r'(?:向|往)?(?P<d>左|右)(?:转|旋转|拐)' + _ZH_NUM + _ZH_UNIT, t) or \
        re.fullmatch(r'(?:向|往)?(?P<d>左|右)(?:转|旋转)', t)
    if m:
        th = 'หมุน' + ('ซ้าย' if m.group('d') == '左' else 'ขวา')
        return _zh_with(th, m, 'องศา') if 'n' in m.groupdict() else th
    m = re.fullmatch(r'(?:向|往)?(?P<d>左|右)(?:移|平移|走|移动|横移|滑)(?:动)?' + _ZH_NUM + _ZH_UNIT, t) or \
        re.fullmatch(r'(?:向|往)(?P<d>左|右)' + _ZH_NUM + _ZH_UNIT, t)
    if m:
        return _zh_with('สไลด์' + ('ซ้าย' if m.group('d') == '左' else 'ขวา'), m)
    m = re.fullmatch(r'(?:向|往)?(?P<f>左前|右前|左后|右后)(?:方)?(?:走|移动|移)?' + _ZH_NUM + _ZH_UNIT, t)
    if m:
        f = m.group('f')
        return _zh_with(f'เฉียง{"หน้า" if f[1] == "前" else "หลัง"}{"ซ้าย" if f[0] == "左" else "ขวา"}', m)
    m = re.fullmatch(r'(?:向前|往前|前进|直走|向前走|往前走|前行)(?:走|进)?' + _ZH_NUM + _ZH_UNIT, t)
    if m:
        return _zh_with('เดินหน้า', m)
    m = re.fullmatch(r'(?:后退|向后|往后|倒车|退后)(?:走|退)?' + _ZH_NUM + _ZH_UNIT, t)
    if m:
        return _zh_with('ถอยหลัง', m)
    if re.fullmatch(r'(?:跟着我|跟我来|跟我走|跟随我|跟着我走|过来|到我这里来)', t):
        return 'ตามฉัน'
    if re.fullmatch(r'(?:跳舞|跳个舞|跳一支舞|跳支舞|来跳舞)', t):
        return 'เต้น'
    m = re.fullmatch(r'(?:找|寻找|找一下|找找|去找|帮我找|搜索)(?:一下)?(?P<o>.+)|(?P<o2>.+)在哪(?:里|儿)?', t)
    if m:
        o_txt = m.group('o') or m.group('o2')
        o = zh_object(o_txt)
        if o:
            return 'ไปหา' + o
        return 'ไปที่' + o_txt
    m = re.fullmatch(r'(?:去|到|走到|前往|导航到|带我去|开到|回到|回|过去)(?P<name>.+?)(?:去|那里|那儿)?', t)
    if m:
        return 'ไปที่' + m.group('name')
    return None


def to_thai(text, lang):
    """คำสั่งภาษา lang -> ประโยคไทยมาตรฐาน; None = ไม่ใช่คำสั่งที่รู้จัก"""
    lang = norm_lang(lang)
    if lang == 'th' or not text or has_thai(text):
        return text
    return _zh_to_thai(text) if lang == 'zh' or _CJK.search(text) else _en_to_thai(text)


def bare(text, lang):
    """ข้อความดิบที่ทำความสะอาดแล้ว (ใช้เป็นชื่อจุดตอนหุ่นถามว่าหมายถึงที่ไหน)"""
    if norm_lang(lang) == 'zh':
        t = _ZH_PUNCT.sub('', text.translate(_T2S))
        return _ZH_TAIL.sub('', _ZH_LEAD.sub('', t))
    t = re.sub(r'\s+', ' ', _EN_PUNCT.sub(' ', text.lower())).strip(' .')
    return re.sub(r'^(?:the|a|my)\s+', '', _EN_TAIL.sub('', _EN_LEAD.sub('', t)))


# ------------------------------------------------------------------ คำตอบ ไทย -> en / zh
_DIR_EN = {'เดินหน้า': 'forward', 'ถอยหลัง': 'backward', 'ซ้าย': 'left', 'ขวา': 'right',
           'เฉียงหน้าซ้าย': 'diagonally forward-left', 'เฉียงหน้าขวา': 'diagonally forward-right',
           'เฉียงหลังซ้าย': 'diagonally back-left', 'เฉียงหลังขวา': 'diagonally back-right'}
_DIR_ZH = {'เดินหน้า': '前进', 'ถอยหลัง': '后退', 'ซ้าย': '左', 'ขวา': '右',
           'เฉียงหน้าซ้าย': '向左前方', 'เฉียงหน้าขวา': '向右前方', 'เฉียงหลังซ้าย': '向左后方', 'เฉียงหลังขวา': '向右后方'}


def _list_en(s):
    return s.replace(' และ ', ' and ').replace(' หรือ ', ' or ')


def _list_zh(s):
    return s.replace(', ', '、').replace(' และ ', '和').replace(' หรือ ', '还是')


def _o(lang):
    return lambda m, k='x': obj_name(m.group(k), lang)


# (regex ไทย, คำแปลอังกฤษ, คำแปลจีน) — ค่าเป็น str.format ด้วย group ของ regex หรือฟังก์ชัน f(m)
REPLIES = [
    (r'หยุดแล้วครับ', 'Stopped.', '已停止。'),
    (r'ไม่เข้าใจคำสั่ง', "Sorry, I didn't understand that.", '抱歉，我没听懂。'),
    (r'ได้เลย ผมจะเดินตามคุณครับ', "Okay, I'll follow you.", '好的，我跟着你。'),
    (r'ได้เลย ผมจะตาม(?P<x>.+)ครับ', lambda m: f"Okay, I'll follow the {obj_name(m['x'], 'en')}.",
     lambda m: f'好的，我跟着{obj_name(m["x"], "zh")}。'),
    (r'กำลังหา(?P<x>.+)ครับ', lambda m: f"Looking for the {obj_name(m['x'], 'en')}.",
     lambda m: f'正在找{obj_name(m["x"], "zh")}。'),
    (r'ได้เลย เต้นท่า(?P<x>.+)ครับ', "Okay, let's dance!", '好的，我来跳舞！'),
    (r'(?P<d>เดินหน้า|ถอยหลัง) (?P<v>[\d\.]+) เมตรครับ', lambda m: f'Moving {_DIR_EN[m["d"]]} {m["v"]} m.',
     lambda m: f'{_DIR_ZH[m["d"]]}{m["v"]}米。'),
    (r'สไลด์(?P<d>ซ้าย|ขวา) (?P<v>[\d\.]+) เมตรครับ', lambda m: f'Sliding {_DIR_EN[m["d"]]} {m["v"]} m.',
     lambda m: f'向{_DIR_ZH[m["d"]]}平移{m["v"]}米。'),
    (r'วิ่ง(?P<d>เฉียง\S+) (?P<v>[\d\.]+) เมตรครับ', lambda m: f'Moving {_DIR_EN[m["d"]]} {m["v"]} m.',
     lambda m: f'{_DIR_ZH[m["d"]]}移动{m["v"]}米。'),
    (r'หมุน(?P<d>ซ้าย|ขวา) (?P<v>[\d\.]+) องศาครับ', lambda m: f'Turning {_DIR_EN[m["d"]]} {m["v"]} degrees.',
     lambda m: f'向{_DIR_ZH[m["d"]]}转{m["v"]}度。'),
    # นำทาง (nav_voice / nav_node)
    (r'กำลังไป(?P<n>.+)ครับ', 'Going to {n}.', '正在去{n}。'),
    (r'ถึงเป้าหมายแล้วครับ', 'I have arrived.', '已到达目的地。'),
    (r'ถึง(?P<n>.+)แล้วครับ', 'I have arrived at {n}.', '已到达{n}。'),
    (r'ไปไม่ถึงครับ', "I couldn't get there.", '我到不了那里。'),
    (r'ขอโทษครับ (?P<e>.+)', 'Sorry: {e}', '抱歉：{e}'),
    (r'จำจุด(?P<n>.+)แล้วครับ อย่าลืมบันทึกแผนที่ด้วยนะครับ',
     'Saved this spot as {n}. Remember to save the map too.', '已把这里记为{n}。别忘了保存地图。'),
    (r'จำจุด(?P<n>.+)แล้วครับ', 'Saved this spot as {n}.', '已把这里记为{n}。'),
    (r'มีจุดชื่อ(?P<n>.+)อยู่แล้ว จะย้ายมาตรงนี้ไหมครับ ตอบ ใช่ หรือ ไม่',
     '{n} already exists. Move it here? Say yes or no.', '已经有{n}了，要改到这里吗？请说是或不是。'),
    (r'มีแผนที่ชื่อ (?P<n>.+) อยู่แล้ว จะบันทึกทับไหมครับ ตอบ ใช่ หรือ ไม่',
     'A map named {n} already exists. Overwrite it? Say yes or no.', '已经有叫{n}的地图了，要覆盖吗？请说是或不是。'),
    (r'ไม่ทับครับ', 'Okay, I kept the old one.', '好的，不覆盖。'),
    (r'โอเคครับ ไม่ไปครับ', "Okay, I won't go.", '好的，不去了。'),
    (r'หมายถึง(?P<n>.+?)ใช่ไหมครับ', 'Did you mean {n}?', '你是说{n}吗？'),
    (r'หมายถึง(?P<n>.+) ครับ', lambda m: f'Did you mean {_list_en(m["n"])}?',
     lambda m: f'你是说{_list_zh(m["n"])}？'),
    (r'ไม่พบจุดชื่อ(?P<n>.+?)ครับ จุดที่มีคือ (?P<l>.+)', lambda m: f'No place called {m["n"]}. Saved places: {_list_en(m["l"])}.',
     lambda m: f'没有叫{m["n"]}的地方。已保存的地点：{_list_zh(m["l"])}。'),
    (r'ไม่พบจุดชื่อ(?P<n>.+?)ครับ ยังไม่มีจุดที่บันทึกไว้เลยครับ', 'No place called {n}. No places are saved yet.',
     '没有叫{n}的地方，还没有保存任何地点。'),
    (r'มี (?P<k>\d+) จุดครับ: (?P<l>.+)', lambda m: f'{m["k"]} saved places: {_list_en(m["l"])}.',
     lambda m: f'有{m["k"]}个地点：{_list_zh(m["l"])}。'),
    (r'ยังไม่มีจุดที่บันทึกไว้ครับ.*', 'No places saved yet. Go to a spot and say "this is" followed by a name.',
     '还没有保存地点。到想要的位置说“这里是”加名字。'),
    (r'เริ่มสร้างแผนที่ครับ.*', 'Starting to build a map. Please wait, then drive me around.',
     '开始建图，请稍等，然后带我到处走走。'),
    (r'กำลังสร้างแผนที่อยู่แล้วครับ', "I'm already building a map.", '已经在建图了。'),
    (r'กำลังบันทึกแผนที่ (?P<n>.+) ครับ', 'Saving map {n}.', '正在保存地图{n}。'),
    (r'บันทึกแผนที่ (?P<n>.+) แล้วครับ', 'Map {n} saved.', '地图{n}已保存。'),
    (r'จะให้ตั้งชื่อแผนที่ว่าอะไรครับ.*', 'What should I name the map? For example: save map as home.',
     '地图叫什么名字？比如：保存地图为家。'),
    (r'ต้องอยู่ในโหมดสร้างแผนที่ก่อนครับ.*', 'I need to be in mapping mode first. Say "start mapping".',
     '需要先进入建图模式。请说“开始建图”。'),
    (r'ระบบสร้างแผนที่ยังไม่พร้อมครับ.*', 'Mapping is not ready yet, please wait.', '建图系统还没准备好，请稍等。'),
    (r'ต้องสร้างแผนที่หรือเปิดนำทางก่อนครับ.*', 'Please start mapping or navigation first, so I know where I am.',
     '请先开始建图或导航，我才知道自己在哪。'),
    (r'ผมยังไม่รู้ตำแหน่งตัวเองบนแผนที่ครับ.*', "I don't know where I am on the map yet. Try again in a moment.",
     '我还不知道自己在地图上的位置，请稍后再试。'),
    (r'ระบบนำทางกำลังเปิดอยู่.*', 'Navigation is starting up. Please wait and try again.', '导航正在启动，请稍后再试。'),
    (r'ระบบนำทางยังไม่เปิดครับ.*', 'Navigation is off. Say "start mapping" or press the navigation button first.',
     '导航还没开启。请先说“开始建图”或按导航按钮。'),
    (r'ระบบนำทางยังไม่พร้อมครับ.*', 'Navigation is not ready yet.', '导航还没准备好。'),
    (r'ระบบแผนที่ไม่ได้เปิดครับ.*', 'The map system is not running.', '地图系统没有运行。'),
    (r'ชื่อ(?:จุด|แผนที่) (?P<n>.+) ใช้ไม่ได้ครับ.*', "The name {n} can't be used. Try a short simple name.",
     '名字{n}不能用，请换个简短的名字。'),
    (r'รอสักครู่ครับ ระบบกำลัง.*', 'Please wait a moment, the system is busy.', '请稍等，系统正忙。'),
    # ตามหา / เดินตาม (behavior_node / intent_node)
    (r'เจอแล้วครับ', 'Found it!', '找到了！'),
    (r'เจอ(?P<x>.+?)แล้วครับ ห่างประมาณ (?P<v>[\d\.]+) เมตร', lambda m: f'Found the {obj_name(m["x"], "en")}, about {m["v"]} m away.',
     lambda m: f'找到{obj_name(m["x"], "zh")}了，大约{m["v"]}米远。'),
    (r'เจอ(?P<x>.+?)แล้ว(?:ครับ)? อยู่ตรงหน้าครับ', lambda m: f'Found the {obj_name(m["x"], "en")}, right in front of me.',
     lambda m: f'找到{obj_name(m["x"], "zh")}了，就在前面。'),
    (r'เจอ(?P<x>.+?)แล้วครับ', lambda m: f'Found the {obj_name(m["x"], "en")}.',
     lambda m: f'找到{obj_name(m["x"], "zh")}了。'),
    (r'หา(?P<x>.+?)ไม่เจอครับ', lambda m: f"I couldn't find the {obj_name(m['x'], 'en')}.",
     lambda m: f'没找到{obj_name(m["x"], "zh")}。'),
    (r'มองไม่เห็น(?P<x>.+?)เลยครับ', lambda m: f"I can't see any {obj_name(m['x'], 'en')}.",
     lambda m: f'完全看不到{obj_name(m["x"], "zh")}。'),
    (r'แถวนี้ไม่เห็น(?P<x>.+?)ครับ.*', lambda m: f"No {obj_name(m['x'], 'en')} around here. Let me look elsewhere.",
     lambda m: f'这附近没有{obj_name(m["x"], "zh")}，我去别处看看。'),
    (r'ไม่เห็นคุณแล้วครับ กำลังมองหา', "I lost sight of you, looking around.", '看不到你了，正在找。'),
    (r'หาไม่เจอครับ หยุดเดินตามแล้ว', "I can't find you, so I stopped following.", '找不到你，已停止跟随。'),
    (r'ไม่ได้รับภาพจากกล้องครับ.*', 'No image from the camera. Please check the camera.', '没有收到摄像头画面，请检查摄像头。'),
    (r'ผมจำได้ว่าเห็น(?P<x>.+?)อยู่แถวนั้น กำลังเดินไปครับ',
     lambda m: f'I remember seeing the {obj_name(m["x"], "en")} over there. Heading there now.',
     lambda m: f'我记得在那边看到过{obj_name(m["x"], "zh")}，正在过去。'),
    (r'ได้เลยครับ ให้ผมตามหาอะไรครับ.*', 'Sure, what should I look for?', '好的，要我找什么？'),
]
_REPLIES = [(re.compile(p + r'$'), en, zh) for p, en, zh in REPLIES]


def reply(text, lang):
    """คำตอบภาษาไทยของระบบ -> ภาษาที่เลือก (ไม่รู้จัก -> คืนข้อความเดิม)"""
    lang = norm_lang(lang)
    if lang == 'th' or not text or not has_thai(text):
        return text
    s = text.strip()
    for rx, en, zh in _REPLIES:
        m = rx.match(s)
        if m:
            tpl = en if lang == 'en' else zh
            return tpl(m) if callable(tpl) else tpl.format(**m.groupdict())
    return text
