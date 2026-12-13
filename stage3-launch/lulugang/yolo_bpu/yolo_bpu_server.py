#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""YOLO11n on RDK X5 BPU + Astra Pro RGB camera  (runs on the HOST, python3.10)

hbm_runtime (BPU) exists only for the host's python3.10, while ROS 2 Jazzy runs in a
Docker container (python3.12). This process does camera + inference and sends results
over UDP on localhost; yolo_relay.py (inside the container) publishes them to ROS 2.

  UDP 127.0.0.1:<port>    detections JSON  (same schema as voice_control yolo_node)
  UDP 127.0.0.1:<port+1>  JPEG frames      (-> /image_raw/compressed)
"""
import argparse
import json
import socket
import sys
import time

import cv2

DEMO = '/app/pydev_demo/02_detection_sample/02_ultralytics_yolo11'
sys.path.insert(0, DEMO)
sys.path.insert(0, '/app/pydev_demo')
import ultralytics_yolo11 as U  # noqa: E402  (D-Robotics demo: class YoloV11)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--device', default='/dev/video0', help='Astra Pro RGB (UVC)')
    p.add_argument('--width', type=int, default=640)
    p.add_argument('--height', type=int, default=480)
    p.add_argument('--model', default=f'{DEMO}/yolo11n_detect_bayese_640x640_nv12.bin')
    p.add_argument('--labels', default=f'{DEMO}/coco_classes.names')
    p.add_argument('--conf', type=float, default=0.4)
    p.add_argument('--nms', type=float, default=0.45)
    p.add_argument('--max-fps', type=float, default=15.0, help='YOLO rate')
    p.add_argument('--jpeg-fps', type=float, default=10.0, help='image rate (0 = off)')
    p.add_argument('--jpeg-quality', type=int, default=70)
    p.add_argument('--port', type=int, default=5600)
    a = p.parse_args()

    names = [l.strip() for l in open(a.labels) if l.strip()]
    yolo = U.YoloV11(argparse.Namespace(model_path=a.model, score_thres=a.conf, nms_thres=a.nms))
    yolo.set_scheduling_params(priority=0, bpu_cores=[0])

    cap = cv2.VideoCapture(a.device, cv2.CAP_V4L2)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, a.width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, a.height)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    if not cap.isOpened():
        sys.exit(f'cannot open camera {a.device}')

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    det_addr, img_addr = ('127.0.0.1', a.port), ('127.0.0.1', a.port + 1)
    det_dt = 1.0 / a.max_fps if a.max_fps > 0 else 0
    img_dt = 1.0 / a.jpeg_fps if a.jpeg_fps > 0 else None
    t_det = t_img = t_log = 0.0
    n = 0
    print(f'[yolo_bpu] camera {a.device} {a.width}x{a.height}, model {a.model}, udp {a.port}/{a.port + 1}',
          flush=True)

    while True:
        ok, frame = cap.read()
        if not ok:
            print('[yolo_bpu] camera read failed, retrying', flush=True)
            time.sleep(0.5)
            continue
        now = time.time()
        h, w = frame.shape[:2]

        if img_dt and now - t_img >= img_dt:
            t_img = now
            q = a.jpeg_quality
            while True:
                ok, jpg = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, q])
                if not ok or len(jpg) < 60000 or q <= 30:
                    break
                q -= 10  # UDP datagram limit ~64 KB
            if ok and len(jpg) < 65000:
                sock.sendto(jpg.tobytes(), img_addr)

        if now - t_det >= det_dt:
            t_det = now
            t0 = time.time()
            boxes, ids, scores = yolo.post_process(yolo.forward(yolo.pre_process(frame)), w, h)
            ms = (time.time() - t0) * 1000
            dets = []
            for box, c, s in zip(boxes, ids, scores):
                c = int(c)
                dets.append({'cls': c, 'name': names[c] if c < len(names) else str(c),
                             'conf': round(float(s), 3), 'box': [round(float(v), 1) for v in box]})
            sock.sendto(json.dumps({'stamp': now, 'w': w, 'h': h, 'ms': round(ms, 1),
                                    'dets': dets}).encode(), det_addr)
            n += 1
            if now - t_log > 10:
                print(f'[yolo_bpu] {n / max(now - t_log, 1e-3):.1f} fps, {ms:.1f} ms, '
                      f'{len(dets)} dets', flush=True) if t_log else None
                t_log, n = now, 0


if __name__ == '__main__':
    main()
