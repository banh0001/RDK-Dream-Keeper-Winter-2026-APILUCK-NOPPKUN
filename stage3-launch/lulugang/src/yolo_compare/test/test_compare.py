# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from yolo_compare.engines import decode_yolo11, iou, letterbox_params, match, nms_classwise  # noqa: E402
from yolo_compare.server import EngineStats, summarize  # noqa: E402


def test_letterbox_640x480():
    s, px, py, nw, nh = letterbox_params(640, 480)
    assert s == 1.0 and (nw, nh) == (640, 480) and (px, py) == (0, 80)


def _raw(boxes):
    """สร้างผลดิบแบบ yolo11 (1, 84, N) จาก [(cx, cy, w, h, cls, score)] ในพิกัด 640x640"""
    out = np.zeros((1, 84, len(boxes)), np.float32)
    for i, (cx, cy, w, h, c, s) in enumerate(boxes):
        out[0, :4, i] = (cx, cy, w, h)
        out[0, 4 + c, i] = s
    return out


def test_decode_maps_back_and_nms():
    # ภาพ 640x480 -> pad บน 80 px; กล่องซ้อนกัน 2 อัน class เดียวกัน -> เหลือ 1, อีก class เก็บไว้
    out = _raw([(320, 320, 100, 100, 0, 0.9), (322, 322, 100, 100, 0, 0.8),
                (320, 320, 100, 100, 39, 0.7), (100, 100, 20, 20, 5, 0.2)])
    d = decode_yolo11(out, 640, 480, conf=0.4, nms=0.45)
    assert [x['cls'] for x in d] == [0, 39]
    assert d[0]['name'] == 'person' and d[1]['name'] == 'bottle'
    assert d[0]['box'] == [270.0, 190.0, 370.0, 290.0]


def test_nms_keeps_best():
    b = np.array([[0, 0, 10, 10], [1, 1, 10, 10], [50, 50, 60, 60]], np.float32)
    keep = nms_classwise(b, np.array([0.5, 0.9, 0.7]), np.array([0, 0, 0]), 0.45)
    assert keep == [1, 2]


def test_match_counts():
    a = [{'cls': 0, 'box': [0, 0, 10, 10]}, {'cls': 1, 'box': [20, 20, 30, 30]}]
    b = [{'cls': 0, 'box': [1, 1, 10, 10]}, {'cls': 2, 'box': [20, 20, 30, 30]}]
    pairs, oa, ob = match(a, b)
    assert len(pairs) == 1 and oa == 1 and ob == 1
    assert abs(pairs[0][2] - iou(a[0]['box'], b[0]['box'])) < 1e-9


def test_stats_summary():
    st = EngineStats()
    for i in range(10):
        st.add((float(i), 1.0, 2.0, 3.0, 6.0 + i, 2, 5.0))
    s = st.summary()
    assert s['n'] == 10 and s['total']['min'] == 6.0 and s['infer']['mean'] == 2.0
    assert summarize([])['mean'] is None
