# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""yolo_node: ตรวจจับวัตถุจากกล้องด้วย YOLO (ultralytics) บน CPU

รับ  : <camera_topic>/compressed  (sensor_msgs/CompressedImage, JPEG)
ส่ง  : /yolo/detections  (std_msgs/String JSON สำหรับหน้าเว็บ)
       /yolo/detections_msg (vision_msgs/Detection2DArray สำหรับ node อื่น)

ประหยัด CPU (ใช้ร่วมกับ ASR/LLM/TTS บนเครื่องเดียว):
- ประมวลผลเฉพาะภาพล่าสุด (ทิ้งภาพที่ค้าง) และไม่เกิน max_fps
- ไม่มีใคร subscribe ผลลัพธ์ -> ไม่ประมวลผลเลย (web_server จะ subscribe เฉพาะตอนมีคนเปิด YOLO บนหน้าเว็บ)
"""
import json
import os
import threading
import time

import numpy as np
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import String

from .coco_th import thai_name

try:
    from vision_msgs.msg import Detection2D, Detection2DArray, ObjectHypothesisWithPose
except ImportError:  # vision_msgs ไม่จำเป็น
    Detection2DArray = None


class YoloNode(Node):
    def __init__(self):
        super().__init__('yolo_node')
        self.declare_parameter('camera_topic', '/image_raw')
        # ดาวน์โหลดอัตโนมัติครั้งแรก (~5.4 MB) ไว้ใน ~/.cache (ไม่ให้ไปโผล่ในโฟลเดอร์ที่รัน launch)
        self.declare_parameter('model', '~/.cache/voice_control/yolo11n.pt')
        self.declare_parameter('imgsz', 480)                # เล็กลง = เร็วขึ้น (CPU)
        self.declare_parameter('conf', 0.4)
        self.declare_parameter('max_fps', 4.0)
        self.declare_parameter('num_threads', 4)            # เหลือ CPU ให้ ASR/LLM
        self.declare_parameter('classes', [-1])             # [-1] = ทุกคลาส, หรือเช่น [0] = เฉพาะคน

        gp = lambda n: self.get_parameter(n).value  # noqa: E731
        self.topic = gp('camera_topic').rstrip('/') + '/compressed'
        self.pub_json = self.create_publisher(String, '/yolo/detections', 10)
        self.pub_msg = (self.create_publisher(Detection2DArray, '/yolo/detections_msg', 10)
                        if Detection2DArray else None)
        self.pub_status = self.create_publisher(String, '/yolo/status', 10)
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT)
        self.sub = None
        self.qos = qos
        self.create_timer(1.0, self._manage)

        self.model = None
        self.names = {}
        self._frame = None
        self._cv = threading.Condition()
        self._alive = True
        self._state = 'loading'
        self._stats = {'fps': 0.0, 'ms': 0.0}
        threading.Thread(target=self._worker, daemon=True).start()

    # ---------- เปิด/ปิดการรับภาพตามว่ามีคนใช้ผลหรือไม่ ----------
    def _wanted(self):
        # มี YOLO ตัวอื่นส่ง /yolo/detections อยู่แล้ว (เช่น yolo_bpu_relay บนบอร์ด RDK X5) -> ไม่ต้องรันซ้ำบน PC
        # ไม่อย่างนั้นจะได้ผลตรวจจับปนกัน 2 แหล่ง และดึงภาพจากบอร์ดผ่าน WiFi เพิ่มอีก 1 ชุด
        if self.count_publishers('/yolo/detections') > 1:
            return False
        n = self.pub_json.get_subscription_count()
        if self.pub_msg is not None:
            n += self.pub_msg.get_subscription_count()
        return n > 0

    def _manage(self):
        want = self._wanted() and self.model is not None
        if want and self.sub is None:
            self.sub = self.create_subscription(CompressedImage, self.topic, self._on_image, self.qos)
            self.get_logger().info(f'มีคนใช้ผล YOLO -> เริ่มประมวลผลภาพจาก {self.topic}')
        elif not want and self.sub is not None:
            self.destroy_subscription(self.sub)
            self.sub = None
            self.get_logger().info('ไม่มีคนใช้ผล YOLO -> หยุดประมวลผล')
        if self.count_publishers('/yolo/detections') > 1:
            return                     # ให้สถานะมาจาก YOLO ตัวที่ทำงานจริง ไม่ส่ง 'idle' ไปทับ
        state = self._state if self.model is None else ('running' if self.sub else 'idle')
        self.pub_status.publish(String(data=json.dumps(
            {'state': state, 'model': self.get_parameter('model').value, **self._stats}, ensure_ascii=False)))

    def _on_image(self, msg):
        with self._cv:
            self._frame = msg          # เก็บเฉพาะภาพล่าสุด
            self._cv.notify()

    # ---------- โหลดโมเดลและประมวลผล ----------
    def _load(self):
        gp = lambda n: self.get_parameter(n).value  # noqa: E731
        try:
            import torch
            torch.set_num_threads(max(1, int(gp('num_threads'))))
            from ultralytics import YOLO
            t0 = time.time()
            path = os.path.expanduser(gp('model'))
            if os.sep in path:
                os.makedirs(os.path.dirname(path), exist_ok=True)
            self.model = YOLO(path)
            self.names = self.model.names
            self.model.predict(np.zeros((gp('imgsz'), gp('imgsz'), 3), np.uint8),
                               imgsz=gp('imgsz'), verbose=False)          # warm-up
            self.get_logger().info(f'โหลด YOLO {gp("model")} สำเร็จ ({time.time() - t0:.1f} s, '
                                   f'{len(self.names)} คลาส)')
            return True
        except Exception as e:  # noqa: BLE001
            self._state = 'error'
            self.get_logger().error(f'โหลด YOLO ไม่สำเร็จ: {e!r} (pip install ultralytics)')
            return False

    def _worker(self):
        import cv2
        if not self._load():
            return
        last = 0.0
        n_done, t_win = 0, time.monotonic()
        while self._alive:
            with self._cv:
                while self._frame is None and self._alive:
                    self._cv.wait(timeout=0.5)
                msg, self._frame = self._frame, None
            if msg is None:
                continue
            gp = lambda n: self.get_parameter(n).value  # noqa: E731
            wait = 1.0 / max(gp('max_fps'), 0.1) - (time.monotonic() - last)
            if wait > 0:
                time.sleep(wait)
                with self._cv:                         # ระหว่างรอมีภาพใหม่กว่า -> ใช้ภาพใหม่
                    if self._frame is not None:
                        msg, self._frame = self._frame, None
            last = time.monotonic()
            img = cv2.imdecode(np.frombuffer(bytes(msg.data), np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                continue
            classes = [c for c in gp('classes') if c >= 0] or None
            t0 = time.perf_counter()
            try:
                res = self.model.predict(img, imgsz=gp('imgsz'), conf=gp('conf'), classes=classes,
                                         verbose=False)[0]
            except Exception as e:  # noqa: BLE001
                self.get_logger().warn(f'YOLO ล้มเหลว: {e!r}', throttle_duration_sec=5.0)
                continue
            ms = (time.perf_counter() - t0) * 1000
            self._publish(msg, img.shape, res, ms)
            n_done += 1
            if time.monotonic() - t_win >= 2.0:
                self._stats = {'fps': round(n_done / (time.monotonic() - t_win), 1), 'ms': round(ms, 0)}
                n_done, t_win = 0, time.monotonic()

    def _publish(self, msg, shape, res, ms):
        h, w = shape[:2]
        dets = []
        boxes = res.boxes
        for xyxy, cls, conf in zip(boxes.xyxy.tolist(), boxes.cls.tolist(), boxes.conf.tolist()):
            name = self.names.get(int(cls), str(int(cls)))
            dets.append({'cls': int(cls), 'name': name, 'th': thai_name(name), 'conf': round(conf, 3),
                         'box': [round(v, 1) for v in xyxy]})
        stamp = msg.header.stamp
        self.pub_json.publish(String(data=json.dumps({
            'stamp': stamp.sec + stamp.nanosec * 1e-9, 'w': w, 'h': h, 'ms': round(ms, 1),
            'dets': dets}, ensure_ascii=False)))
        if self.pub_msg is not None and self.pub_msg.get_subscription_count():
            arr = Detection2DArray()
            arr.header = msg.header
            for d in dets:
                x1, y1, x2, y2 = d['box']
                det = Detection2D()
                det.header = msg.header
                det.bbox.center.position.x = (x1 + x2) / 2
                det.bbox.center.position.y = (y1 + y2) / 2
                det.bbox.size_x, det.bbox.size_y = x2 - x1, y2 - y1
                hyp = ObjectHypothesisWithPose()
                hyp.hypothesis.class_id = d['name']
                hyp.hypothesis.score = d['conf']
                det.results.append(hyp)
                arr.detections.append(det)
            self.pub_msg.publish(arr)

    def destroy_node(self):
        self._alive = False
        with self._cv:
            self._cv.notify_all()
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = YoloNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
