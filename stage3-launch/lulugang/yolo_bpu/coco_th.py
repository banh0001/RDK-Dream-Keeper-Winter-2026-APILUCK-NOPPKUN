# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""ชื่อภาษาไทยของ 80 คลาสใน COCO (ลำดับเดียวกับโมเดล YOLO ที่ฝึกบน COCO)"""

COCO_TH = {
    'person': 'คน', 'bicycle': 'จักรยาน', 'car': 'รถยนต์', 'motorcycle': 'มอเตอร์ไซค์', 'airplane': 'เครื่องบิน',
    'bus': 'รถบัส', 'train': 'รถไฟ', 'truck': 'รถบรรทุก', 'boat': 'เรือ', 'traffic light': 'ไฟจราจร',
    'fire hydrant': 'หัวดับเพลิง', 'stop sign': 'ป้ายหยุด', 'parking meter': 'มิเตอร์จอดรถ', 'bench': 'ม้านั่ง',
    'bird': 'นก', 'cat': 'แมว', 'dog': 'สุนัข', 'horse': 'ม้า', 'sheep': 'แกะ', 'cow': 'วัว', 'elephant': 'ช้าง',
    'bear': 'หมี', 'zebra': 'ม้าลาย', 'giraffe': 'ยีราฟ', 'backpack': 'กระเป๋าเป้', 'umbrella': 'ร่ม',
    'handbag': 'กระเป๋าถือ', 'tie': 'เนคไท', 'suitcase': 'กระเป๋าเดินทาง', 'frisbee': 'จานร่อน', 'skis': 'สกี',
    'snowboard': 'สโนว์บอร์ด', 'sports ball': 'ลูกบอล', 'kite': 'ว่าว', 'baseball bat': 'ไม้เบสบอล',
    'baseball glove': 'ถุงมือเบสบอล', 'skateboard': 'สเก็ตบอร์ด', 'surfboard': 'กระดานโต้คลื่น',
    'tennis racket': 'ไม้เทนนิส', 'bottle': 'ขวด', 'wine glass': 'แก้วไวน์', 'cup': 'แก้ว', 'fork': 'ส้อม',
    'knife': 'มีด', 'spoon': 'ช้อน', 'bowl': 'ชาม', 'banana': 'กล้วย', 'apple': 'แอปเปิล', 'sandwich': 'แซนด์วิช',
    'orange': 'ส้ม', 'broccoli': 'บรอกโคลี', 'carrot': 'แครอท', 'hot dog': 'ฮอตดอก', 'pizza': 'พิซซ่า',
    'donut': 'โดนัท', 'cake': 'เค้ก', 'chair': 'เก้าอี้', 'couch': 'โซฟา', 'potted plant': 'กระถางต้นไม้',
    'bed': 'เตียง', 'dining table': 'โต๊ะ', 'toilet': 'ชักโครก', 'tv': 'ทีวี', 'laptop': 'โน้ตบุ๊ก',
    'mouse': 'เมาส์', 'remote': 'รีโมต', 'keyboard': 'คีย์บอร์ด', 'cell phone': 'มือถือ', 'microwave': 'ไมโครเวฟ',
    'oven': 'เตาอบ', 'toaster': 'เครื่องปิ้งขนมปัง', 'sink': 'อ่างล้างมือ', 'refrigerator': 'ตู้เย็น',
    'book': 'หนังสือ', 'clock': 'นาฬิกา', 'vase': 'แจกัน', 'scissors': 'กรรไกร', 'teddy bear': 'ตุ๊กตาหมี',
    'hair drier': 'ไดร์เป่าผม', 'toothbrush': 'แปรงสีฟัน',
}


def thai_name(name: str) -> str:
    return COCO_TH.get(name, name)
