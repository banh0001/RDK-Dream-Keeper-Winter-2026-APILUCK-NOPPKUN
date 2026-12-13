# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""YOLO11n สองแบบบนบอร์ดเดียวกัน: BPU (D-Robotics hbm_runtime) กับ CPU (ONNX)

ทั้งสองคืนผลรูปแบบเดียวกัน: list ของ dict {cls, name, conf, box:[x1,y1,x2,y2]} (พิกเซลของภาพจริง)
และเวลาแยกเป็น 3 ช่วง pre / infer / post (ms) เพื่อเทียบว่าช่วงไหนกินเวลา
"""
import argparse
import os
import sys
import time

import numpy as np

try:
    import cv2
except ImportError:          # ทดสอบฟังก์ชันล้วนได้แม้ไม่มี cv2
    cv2 = None

COCO = ['person', 'bicycle', 'car', 'motorcycle', 'airplane', 'bus', 'train', 'truck', 'boat',
        'traffic light', 'fire hydrant', 'stop sign', 'parking meter', 'bench', 'bird', 'cat', 'dog',
        'horse', 'sheep', 'cow', 'elephant', 'bear', 'zebra', 'giraffe', 'backpack', 'umbrella',
        'handbag', 'tie', 'suitcase', 'frisbee', 'skis', 'snowboard', 'sports ball', 'kite',
        'baseball bat', 'baseball glove', 'skateboard', 'surfboard', 'tennis racket', 'bottle',
        'wine glass', 'cup', 'fork', 'knife', 'spoon', 'bowl', 'banana', 'apple', 'sandwich', 'orange',
        'broccoli', 'carrot', 'hot dog', 'pizza', 'donut', 'cake', 'chair', 'couch', 'potted plant',
        'bed', 'dining table', 'toilet', 'tv', 'laptop', 'mouse', 'remote', 'keyboard', 'cell phone',
        'microwave', 'oven', 'toaster', 'sink', 'refrigerator', 'book', 'clock', 'vase', 'scissors',
        'teddy bear', 'hair drier', 'toothbrush']

BPU_DEMO = '/app/pydev_demo/02_detection_sample/02_ultralytics_yolo11'
BPU_MODEL = BPU_DEMO + '/yolo11n_detect_bayese_640x640_nv12.bin'


def _det(c, s, box):
    c = int(c)
    return {'cls': c, 'name': COCO[c] if 0 <= c < len(COCO) else str(c),
            'conf': round(float(s), 3), 'box': [round(float(v), 1) for v in box]}


# ---------------------------------------------------------------- ฟังก์ชันล้วน (ทดสอบบน PC ได้)

def letterbox_params(w, h, size=640):
    """สเกลและขอบที่ใช้ย่อภาพ w×h ลงกรอบ size×size โดยไม่บิดสัดส่วน -> (scale, pad_x, pad_y, new_w, new_h)"""
    s = min(size / w, size / h)
    nw, nh = int(round(w * s)), int(round(h * s))
    return s, (size - nw) // 2, (size - nh) // 2, nw, nh


def decode_yolo11(out, w, h, size=640, conf=0.4, nms=0.45, max_det=100):
    """แปลงผลดิบของ yolo11 ONNX (1, 84, N) -> boxes ในพิกัดภาพจริง (class-wise NMS)"""
    p = np.asarray(out, dtype=np.float32).reshape(out.shape[-2], out.shape[-1]).T   # (N, 84)
    scores_all = p[:, 4:]
    cls = scores_all.argmax(1)
    scores = scores_all[np.arange(len(cls)), cls]
    keep = scores >= conf
    if not keep.any():
        return []
    p, cls, scores = p[keep], cls[keep], scores[keep]
    s, px, py, _, _ = letterbox_params(w, h, size)
    cx, cy, bw, bh = p[:, 0], p[:, 1], p[:, 2], p[:, 3]
    x1 = np.clip((cx - bw / 2 - px) / s, 0, w)
    y1 = np.clip((cy - bh / 2 - py) / s, 0, h)
    x2 = np.clip((cx + bw / 2 - px) / s, 0, w)
    y2 = np.clip((cy + bh / 2 - py) / s, 0, h)
    idx = nms_classwise(np.stack([x1, y1, x2, y2], 1), scores, cls, nms)[:max_det]
    return [_det(cls[i], scores[i], (x1[i], y1[i], x2[i], y2[i])) for i in idx]


def nms_classwise(boxes, scores, cls, thr):
    """NMS แยกตาม class (numpy ล้วน) -> index ที่เหลือ เรียงคะแนนมากไปน้อย"""
    order = scores.argsort()[::-1]
    keep = []
    area = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    while order.size:
        i = order[0]
        keep.append(int(i))
        rest = order[1:]
        xx1 = np.maximum(boxes[i, 0], boxes[rest, 0])
        yy1 = np.maximum(boxes[i, 1], boxes[rest, 1])
        xx2 = np.minimum(boxes[i, 2], boxes[rest, 2])
        yy2 = np.minimum(boxes[i, 3], boxes[rest, 3])
        inter = np.clip(xx2 - xx1, 0, None) * np.clip(yy2 - yy1, 0, None)
        iou = inter / np.maximum(area[i] + area[rest] - inter, 1e-9)
        order = rest[(iou <= thr) | (cls[rest] != cls[i])]
    return keep


def iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0.0


def match(da, db, thr=0.5):
    """จับคู่ผลสองชุด (class เดียวกัน, IoU >= thr, greedy ตาม IoU) -> (pairs [(ia, ib, iou)], only_a, only_b)"""
    cand = []
    for i, a in enumerate(da):
        for j, b in enumerate(db):
            if a['cls'] == b['cls']:
                v = iou(a['box'], b['box'])
                if v >= thr:
                    cand.append((v, i, j))
    cand.sort(reverse=True)
    ua, ub, pairs = set(), set(), []
    for v, i, j in cand:
        if i not in ua and j not in ub:
            ua.add(i)
            ub.add(j)
            pairs.append((i, j, v))
    return pairs, len(da) - len(ua), len(db) - len(ub)


# ---------------------------------------------------------------- engines

class Engine:
    key = ''
    label = ''
    available = False
    error = ''
    backend = ''

    def run(self, frame):
        """-> (dets, pre_ms, infer_ms, post_ms)"""
        raise NotImplementedError


class CpuEngine(Engine):
    """yolo11n.onnx บน CPU ของบอร์ด: onnxruntime ถ้ามี ไม่งั้น cv2.dnn"""
    key, label = 'cpu', 'CPU'

    def __init__(self, model, conf=0.4, nms=0.45, threads=0, size=640, backend='auto'):
        self.conf, self.nms, self.size = conf, nms, size
        self.threads = threads or os.cpu_count() or 1
        self.sess = self.net = None
        try:
            if not os.path.isfile(model):
                raise FileNotFoundError(f'ไม่พบโมเดล {model}')
            if backend in ('auto', 'onnxruntime'):
                try:
                    import onnxruntime as ort
                    so = ort.SessionOptions()
                    so.intra_op_num_threads = self.threads
                    so.inter_op_num_threads = 1
                    self.sess = ort.InferenceSession(model, so, providers=['CPUExecutionProvider'])
                    self.inp = self.sess.get_inputs()[0].name
                    self.backend = f'onnxruntime {ort.__version__}'
                except ImportError:
                    if backend == 'onnxruntime':
                        raise
            if self.sess is None:
                cv2.setNumThreads(self.threads)
                self.net = cv2.dnn.readNetFromONNX(model)
                self.net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
                self.net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
                self.backend = f'OpenCV DNN {cv2.__version__}'
            self.backend += f' · {self.threads} threads · FP32'
            self.available = True
        except Exception as e:  # noqa: BLE001
            self.error = f'{type(e).__name__}: {e}'

    def preprocess(self, frame):
        h, w = frame.shape[:2]
        s, px, py, nw, nh = letterbox_params(w, h, self.size)
        canvas = np.full((self.size, self.size, 3), 114, np.uint8)
        canvas[py:py + nh, px:px + nw] = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR)
        return cv2.dnn.blobFromImage(canvas, 1 / 255.0, swapRB=True)          # (1, 3, 640, 640) RGB

    def run(self, frame):
        h, w = frame.shape[:2]
        t0 = time.perf_counter()
        x = self.preprocess(frame)
        t1 = time.perf_counter()
        if self.sess is not None:
            out = self.sess.run(None, {self.inp: x})[0]
        else:
            self.net.setInput(x)
            out = self.net.forward()
        t2 = time.perf_counter()
        dets = decode_yolo11(out, w, h, self.size, self.conf, self.nms)
        t3 = time.perf_counter()
        return dets, (t1 - t0) * 1e3, (t2 - t1) * 1e3, (t3 - t2) * 1e3


class BpuEngine(Engine):
    """yolo11n .bin (INT8, NV12) บน BPU ผ่านคลาส YoloV11 ของตัวอย่าง D-Robotics (ตัวเดียวกับ yolo_bpu_server.py)"""
    key, label = 'bpu', 'BPU'

    def __init__(self, model=BPU_MODEL, conf=0.4, nms=0.45, demo_dir=BPU_DEMO, bpu_core=0):
        self.conf = conf
        try:
            for d in (demo_dir, os.path.dirname(demo_dir.rstrip('/')), '/app/pydev_demo'):
                if d not in sys.path:
                    sys.path.insert(0, d)
            import ultralytics_yolo11 as U   # noqa: E402  (มีเฉพาะบน host ของ RDK X5)
            if not os.path.isfile(model):
                raise FileNotFoundError(f'ไม่พบโมเดล {model}')
            self.yolo = U.YoloV11(argparse.Namespace(model_path=model, score_thres=conf, nms_thres=nms))
            try:
                self.yolo.set_scheduling_params(priority=0, bpu_cores=[bpu_core])
            except Exception:  # noqa: BLE001
                pass
            self.backend = f'hbm_runtime · {os.path.basename(model)} · INT8'
            self.available = True
        except Exception as e:  # noqa: BLE001
            self.error = f'{type(e).__name__}: {e}'

    def run(self, frame):
        h, w = frame.shape[:2]
        t0 = time.perf_counter()
        x = self.yolo.pre_process(frame)          # resize + BGR -> NV12 (ทำบน CPU)
        t1 = time.perf_counter()
        out = self.yolo.forward(x)                # BPU
        t2 = time.perf_counter()
        boxes, ids, scores = self.yolo.post_process(out, w, h)   # decode + NMS (CPU)
        t3 = time.perf_counter()
        dets = [_det(c, s, b) for b, c, s in zip(boxes, ids, scores)]
        return dets, (t1 - t0) * 1e3, (t2 - t1) * 1e3, (t3 - t2) * 1e3
