# yolo_compare — YOLO11n บน RDK X5: BPU vs CPU

เทียบประสิทธิภาพ YOLO11n บน **บอร์ดเดียวกัน** ระหว่างชิปเร่ง AI (**BPU**) กับ **CPU ARM 8 คอร์**
ใช้ภาพจากกล้องสดภาพเดียวกัน, conf/NMS เท่ากัน และแสดงผลบนหน้าเว็บของตัวเอง (พอร์ต 8090)
แพ็กเกจนี้แยกจาก `voice_control` และจาก YOLO ของหุ่น (`yolo_bpu_server.py`) ไม่แก้ไฟล์เดิมเลย

| | BPU | CPU |
|---|---|---|
| โมเดล | `yolo11n_detect_bayese_640x640_nv12.bin` (INT8, ตัวเดียวกับที่หุ่นใช้) | `models/yolo11n.onnx` (FP32, export จาก `yolo11n.pt` ตัวเดียวกับบน PC) |
| รันด้วย | `hbm_runtime` ผ่านคลาส `YoloV11` ของตัวอย่าง D-Robotics | onnxruntime (ถ้าติดตั้ง) หรือ OpenCV DNN |
| pre / post | ทำบน CPU (resize + NV12 / decode + NMS) | ทำบน CPU (letterbox / decode + NMS) |

## วิธีใช้

**1. คัดลอกไปบอร์ด** (บน PC):
```bash
~/lulugang/src/yolo_compare/deploy_to_rdk.sh sunrise@<rdk-ip>
```

**2. ครั้งแรก: ติดตั้ง onnxruntime บนบอร์ด** (แนะนำ เร็วกว่า OpenCV DNN มาก; ถ้าไม่ลงก็ยังรันได้):
```bash
ssh sunrise@<rdk-ip>
python3 -m pip install --user onnxruntime
```

**3. รัน** (บน host ของบอร์ด ไม่ใช่ใน Docker เพราะ `hbm_runtime` มีแค่ที่ host):
```bash
cd ~/yolo_compare && ./run_compare.sh
```
กล้องเปิดได้ทีละโปรแกรม ถ้า `yolo_bpu_server.py` ของ `run_robot.sh` ใช้กล้องอยู่ สคริปต์จะถามก่อนหยุดมัน
(ระหว่างทดสอบ `/yolo/detections` ของหุ่นจะหยุด เดินตาม/ตามหาใช้ไม่ได้) ทดสอบเสร็จให้รัน `~/lulugang/run_robot.sh` ใหม่

**4. เปิดเว็บ** จาก PC หรือมือถือใน WiFi เดียวกัน: `http://<rdk-ip>:8090`

## หน้าเว็บมีอะไร

- **สรุปบนสุด**: BPU เร็วกว่ากี่เท่า, latency, CPU ที่ใช้, อุณหภูมิ, ผลตรวจจับตรงกันกี่ %
- **ภาพสองฝั่งคู่กัน** พร้อมกรอบที่แต่ละฝั่งเจอ และสวิตช์เปิด/ปิดแต่ละฝั่ง
- **ตารางเทียบ**: FPS, ms ต่อเฟรม (เฉลี่ย/p50/p95), เวลาแยก pre / infer / post, CPU ต่อเฟรม, วัตถุต่อเฟรม
- **กราฟแท่ง** เวลาแต่ละขั้น และ **กราฟเส้น** FPS, latency, CPU, อุณหภูมิ ย้อนหลัง
- **ทรัพยากรบอร์ด**: CPU รายคอร์, ความถี่, RAM, อุณหภูมิ, BPU load (ถ้าบอร์ดเปิดให้อ่าน)
- **รอบวัดผล A/B**: กดปุ่มเดียว ระบบวัด BPU อย่างเดียว → CPU อย่างเดียว → พร้อมกัน (อุ่นเครื่อง 3 วินาที + วัด 10–60 วินาทีต่อช่วง)
  ได้ตารางผลที่ไม่ถูกรบกวนจากอีกฝั่ง ดาวน์โหลดเป็น `.csv` / `.json` ไปใส่รายงานได้

ตัวเลขตอนเปิดทั้งสองฝั่งพร้อมกันจะช้ากว่าความจริง เพราะแย่ง CPU กัน (ฝั่ง BPU ก็ใช้ CPU ทำ pre/post)
**ตัวเลขที่ควรใช้เทียบคือรอบวัดผล A/B** ระหว่างวัดแนะนำให้ติ๊ก "แสดงภาพ" ออก เพราะการบีบอัดภาพส่งเว็บก็ใช้ CPU

ผลตรงกัน (agree %) = กรอบที่ class เดียวกันและ IoU ≥ 0.5 ระหว่างสองฝั่งบนเฟรมเดียวกัน ใช้ดูว่าโมเดล INT8 บน BPU
แม่นต่างจาก FP32 บน CPU แค่ไหน

## ตัวเลือก

```
./run_compare.sh --cpu-threads 4        # จำกัดจำนวนคอร์ของฝั่ง CPU (ค่าเริ่มต้น = ทุกคอร์)
./run_compare.sh --cpu-backend opencv   # บังคับใช้ OpenCV DNN
./run_compare.sh --conf 0.25 --port 8091
./run_compare.sh --no-cpu               # BPU อย่างเดียว
./run_compare.sh --source video.mp4     # ใช้ไฟล์วิดีโอแทนกล้อง (ทดสอบ)
```

API: `GET /api/stats`, `/api/history`, `/api/bench.csv`, `/api/history.csv`, `/api/report.json`,
`/stream/{bpu,cpu}.mjpg`, `POST /api/control {"action":"enable","engine":"cpu","enabled":false}` /
`{"action":"bench","seconds":20}` / `{"action":"reset"}`

## ทดสอบบน PC (ไม่มี BPU)

```bash
cd ~/lulugang/src/yolo_compare
/usr/bin/python3 -m pytest -q test
/usr/bin/python3 -m yolo_compare.server --source <รูป.jpg> --port 8091   # ฝั่ง BPU จะขึ้นว่าใช้ไม่ได้
```

## สร้าง yolo11n.onnx ใหม่ (ถ้าต้องการ)

```bash
~/banhrdk/.venv/bin/python -c "from ultralytics import YOLO; YOLO('$HOME/.cache/voice_control/yolo11n.pt').export(format='onnx', imgsz=640, opset=12)"
```
