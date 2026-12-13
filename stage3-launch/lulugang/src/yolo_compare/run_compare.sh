#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
# รันบน host ของ RDK X5 (ไม่ใช่ใน Docker): ./run_compare.sh [--cpu-threads 4] [--port 8090] ...
# กล้องเปิดได้ทีละโปรแกรม -> ถ้า yolo_bpu_server.py (ของ run_robot.sh) ใช้กล้องอยู่ จะถามก่อนหยุดมัน
set -e
cd "$(dirname "$(readlink -f "$0")")"

if pgrep -f yolo_bpu_server.py >/dev/null; then
  echo "yolo_bpu_server.py กำลังใช้กล้องอยู่ (YOLO ของหุ่น: /yolo/detections จะหยุดระหว่างทดสอบ)"
  read -r -p "หยุดมันชั่วคราวเพื่อทดสอบไหม? [y/N] " ans
  if [[ "$ans" =~ ^[Yy]$ ]]; then
    pkill -f yolo_bpu_server.py || true
    sleep 1
    echo "หยุดแล้ว — ทดสอบเสร็จให้รัน ~/lulugang/run_robot.sh ใหม่ (หรือเปิด yolo_bpu_server.py เอง)"
  else
    echo "ยกเลิก"; exit 1
  fi
fi

if ! python3 -c "import onnxruntime" 2>/dev/null; then
  echo "หมายเหตุ: ไม่มี onnxruntime -> ฝั่ง CPU จะใช้ OpenCV DNN แทน (ช้ากว่า)"
  echo "         ติดตั้ง: python3 -m pip install --user onnxruntime"
fi

exec python3 -m yolo_compare.server "$@"
