# voice_control — สั่งหุ่นแมคคานัมด้วยเสียงภาษาไทยผ่านมือถือ

```
มือถือ (Chrome, HTTPS)                          PC (ROS 2 Jazzy)
┌──────────────────────┐  WebSocket   ┌────────────┐ /voice/audio ┌──────────┐ /voice/text
│ กดค้างเพื่อพูด        │ ───PCM 16k──▶│ web_server │─────────────▶│ asr_node │────────────┐
│ ปุ่ม STOP / คำสั่งลัด │ ◀──สถานะ──── │            │─/voice/text──┐ Typhoon ASR│            ▼
└──────────────────────┘              └─────┬──────┘ (ปุ่มลัด)   │ └──────────┘    ┌─────────────┐
                                            │ /voice/stop        └──────────────▶ │ intent_node │
                                            │  (ปุ่ม STOP: ข้าม ASR/LLM)          │ 1. keyword  │
                                            ▼                                     │ 2. qwen3:4b │
                                     ┌───────────────┐ ◀── /voice/intent (JSON) ──└─────────────┘
                                     │ executor_node │ ◀── /voice/stop ("หยุด")
                                     └──────┬────────┘
                                            │ /cmd_vel_voice
                                     ┌──────▼──────┐  joystick(100) > keyboard(90) > voice(50) > follow(40) > nav(10)
                                     │  twist_mux  │──▶ /cmd_vel ──▶ หุ่น / Gazebo
                                     └─────────────┘
```

| Topic | ชนิด | ความหมาย |
|---|---|---|
| `/voice/audio` | `std_msgs/Int16MultiArray` | เสียงหนึ่งประโยค PCM 16 kHz mono |
| `/voice/text` | `std_msgs/String` | ข้อความที่ได้ยิน (หรือจากปุ่มลัด/พิมพ์) |
| `/voice/intent` | `std_msgs/String` (JSON) | `{"action","dir","dist","angle","speed","name", "source","id","text"}` |
| `/voice/reply` | `std_msgs/String` | ข้อความตอบภาษาไทย |
| `/voice/status` | `std_msgs/String` (JSON) | `idle / running / done / stopped / error` + progress |
| `/voice/stop` | `std_msgs/Empty` | หยุดทันที |
| `/voice/reply_audio` | `std_msgs/UInt8MultiArray` | WAV ของเสียงตอบ (tts_node → web_server → มือถือ) |
| `/voice/tts_status` | `std_msgs/String` (JSON) | `loading / ready / error` (+ `used`: gtts/mms) |
| `/yolo/detections` | `std_msgs/String` (JSON) | `{w, h, ms, dets: [{name, th, conf, box: [x1,y1,x2,y2]}]}` |
| `/yolo/detections_msg` | `vision_msgs/Detection2DArray` | ผล YOLO แบบมาตรฐาน ROS |
| `/voice/asr_status` | `std_msgs/String` (JSON) | `loading / ready / busy / error` |
| `/cmd_vel_voice` | `geometry_msgs/Twist` | ทางออกของ executor (เข้า twist_mux) |

### Data Analyzer (`/analyzer`, `web_ui/src/analyzer/`, `bag_analyzer.py`, `data_api.py`)

- **Backend:** `rosbag2_py` อ่าน mcap/sqlite3
  - แตกทุกฟิลด์ตัวเลขเป็นอนุกรมเวลา และเพิ่มฟิลด์อนุพันธ์:
    - quaternion → `roll_deg` / `pitch_deg` / `yaw_deg`
    - array ยาว → `len` / `valid` / `min` / `max` / `mean`
    - JointState → ตามชื่อ joint
    - TF → ตาม `child_frame_id`
    - `header.stamp` → วินาที
  - cache เป็น `.npz` ใน `~/.cache/voice_control/analyzer`: เปิดซ้ำได้ทันที (`/tf` 6,656 ข้อความ ครั้งแรก 1.1 s, ครั้งต่อไป 4 ms)
  - ภาพ / ไลดาร์ / แผนที่ / ข้อความเต็ม อ่านด้วย `seek` เฉพาะเวลาที่ต้องการ (~20 ms)
- **ย่อจุดสำหรับวาดกราฟ:** ใช้ min/max ต่อช่อง ยอดแหลมไม่หาย และโหลดความละเอียดเพิ่มเมื่อซูม ส่วนการ export ใช้ข้อมูลเต็มเสมอ
- **API:** `/api/data/*` (ดูรายการใน docstring ของ `data_api.py`)
- **parameter ของ web_server:**
  - `bag_dir` (`~/bags`): อัด/ลบได้
  - `bag_readonly_dirs` (`['~/rosbag_data']`): เปิดดูได้อย่างเดียว ลบไม่ได้
- **อัด:** ใช้ `ros2 bag record -s mcap` เป็น process group แยก หยุดด้วย SIGINT ให้ metadata ปิดไฟล์ครบ (web_server ปิดการอัดให้เองตอน Ctrl+C) สถานะ `recording` จะเป็นจริงเมื่อ subscribe ครบทุก topic แล้ว (ประมาณ 2.5 s หลังกด)
- **LIVE:** subscribe ผ่าน rosbridge เฉพาะ topic ที่แผงใช้ ใช้กติกาแตกฟิลด์เดียวกับฝั่ง Python ชื่อฟิลด์จึงตรงกันทั้งสองโหมด ภาพสดใช้ `/camera.jpg` แทน (ไม่ส่งภาพผ่าน rosbridge)
- **ทดสอบแล้ว:**
  - bag Nav2 จริง (`4.NAV2_DATA/BCA/my_nav2_bag1`): เปิด, เล่น, ลูกศร ±1 s, ลากซูมแล้วทุกกราฟตาม, สถิติตามช่วง, รูปรายงาน
  - LIVE ด้วยตัวส่งข้อมูลจำลอง: odom 30 Hz, scan 10 Hz
  - อัด → เปิด → export .mat / CSV / zip → ลบ, และลบ bag ใน rosbag_data ถูกปฏิเสธ (403)
- **ข้อควรรู้เรื่อง build:** ถ้า `colcon build` ขึ้น `File exists: .../web_ui/assets/...` ให้ลบ `build/voice_control/web_ui` และ `install/voice_control/share/voice_control/web_ui` แล้ว build ใหม่ (เกิดเมื่อ vite สร้างไฟล์ชื่อใหม่)

### หน้าเว็บ 3D (`web_ui/`)

Vite + TypeScript + Three.js + `urdf-loader` + `roslib` (bundle ทั้งหมดไว้ในเครื่อง ไม่ใช้ CDN)

| URL บน web_server | ทำอะไร |
|---|---|
| `/` | หน้า 3D (`web_ui/dist`) |
| `/ws` | ช่องเสียง/ข้อความเดิม (+ `intent.label`, `intent.keywords`) |
| `/rosbridge` | proxy WSS → `ws://127.0.0.1:9090` (rosbridge ฟังแค่ localhost เพราะหน้า HTTPS ต่อ `ws://` ตรงไม่ได้) |
| `/robot_description` | URDF จาก xacro (`robot_xacro`, ค่าเริ่มต้นเป็นของ LUNA) ใช้ตอนไม่มี robot_state_publisher |
| `/pkg/<pkg>/<path>`, `/file/<abs>` | ไฟล์ mesh ของ `package://` และ `file://` ใน URDF (เฉพาะ .dae/.stl/.obj/.glb/ภาพ) |
| `/camera.mjpg` | สตรีมภาพกล้อง (MJPEG) จาก `<camera_topic>/compressed` และจะ subscribe เฉพาะตอนมีคนดู |
| `/camera.jpg`, `/camera/status` | ภาพนิ่งล่าสุด และสถานะของกล้อง (fps, อายุภาพ, จำนวนคนดู) |
| `/classic` | หน้าเดิมแบบเรียบง่าย |

- **โหมดที่ตรวจเองอัตโนมัติ:**
  - มี `/odom` และ `/clock` = **SIM**
  - มี `/odom` แต่ไม่มี `/clock` = **REAL**
  - ไม่มี `/odom` = **PREVIEW** (จำลองจาก `/cmd_vel_voice` หรือ `/cmd_vel` ด้วย kinematics แมคคานัม)
- **ลำดับการหาโมเดลหุ่น:**
  1. parameter `/robot_state_publisher:robot_description` ผ่าน rosapi (launch เปิด `rosapi_node` ให้)
  2. ถ้าไม่ได้ ใช้ topic `/robot_description` (transient_local)
  3. ถ้าไม่ได้ทั้งสองทาง และยังไม่มีหุ่นต่อ (preview) ใช้ `/robot_description` จาก xacro ของ web_server
- **ป้าย "โมเดล" ที่มุมซ้ายบน:** มี 4 สถานะ คือ กำลังโหลด / URDF / fallback / error
  - โมเดลแมคคานัมสำรองแสดงตั้งแต่เปิดหน้าเว็บ
  - จะสลับไปใช้ URDF ก็ต่อเมื่อโหลด mesh ได้และมองเห็นรูปทรงแล้วเท่านั้น
  - ถ้า mesh ล้มเหลวทั้งหมด จะยังแสดงโมเดลสำรอง และป้ายขึ้น error
- **ดีบัก:**
  - เปิด DevTools → Console แล้วดูบรรทัด `[URDF]`: แสดงจำนวนตัวอักษร, link/joint, URL ของ mesh ทีละไฟล์ (สำเร็จ/ล้มเหลว, เวลา, จำนวนสามเหลี่ยม), ขนาดกล่องขอบเขต และการย่อหน่วยอัตโนมัติถ้าเป็น mm
  - แกน x/y/z (AxesHelper) ที่ฐานหุ่นใช้เทียบกับ trail ได้ ซ่อนด้วย `?axes=0`
- **กล้อง:**
  - launch เปิด `v4l2_camera` ที่ Astra Pro (`/dev/v4l/by-id/usb-Astra_Pro_HD_Camera…-index0`, 640×480) ให้อัตโนมัติ
  - web_server ส่งต่อภาพ JPEG จาก image_transport โดยตรง ไม่ต้องแปลงเป็น base64 ผ่าน rosbridge
  - ทดสอบแล้ว: 30 fps ที่ 640×480 และหยุด subscribe เองเมื่อปิดหน้าเว็บหรือกด "ซ่อน"
- **ไลดาร์:**
  - subscribe `/scan` ผ่าน rosbridge ที่ ~10 Hz (เปลี่ยน topic ได้ด้วย `?scan=/topic`)
  - ตำแหน่งไลดาร์บนหุ่นหาตามลำดับนี้: link ใน URDF ที่ชื่อเดียวกับ `frame_id`, `/tf_static`, ค่าเริ่มต้นสูง 15 cm
  - ทดสอบกับหุ่นจริง (lulugang, sllidar 1080 จุด): จุดใกล้สุดบนเว็บ 0.472 m ที่ −167° ตรงกับ `/scan` และความสูงไลดาร์ 0.140 m ตรงกับ TF
  - โหมด demo ใช้ scan จำลองของห้อง 5×4 m
- **YOLO (`yolo_node`):**
  - โมเดล YOLO11n (ultralytics, สัญญาอนุญาต **AGPL-3.0**) เก็บที่ `~/.cache/voice_control/yolo11n.pt`
  - รับภาพจาก `<camera_topic>/compressed` แล้วส่งผลออก `/yolo/detections` (JSON สำหรับหน้าเว็บ) และ `/yolo/detections_msg` (`vision_msgs/Detection2DArray` สำหรับ node อื่น)
  - ประมวลผลเฉพาะตอนมีคน subscribe ผล (web_server จะ subscribe เฉพาะตอนมีหน้าเว็บเปิดปุ่ม YOLO) และประมวลผลเฉพาะภาพล่าสุด ไม่เกิน `max_fps`
  - ความเร็วบนเครื่องนี้ (i5-12450H, power-saver): ~240 ms/ภาพ ที่ imgsz 480, ~120 ms ที่ 320
  - ทดสอบกับภาพ `bus.jpg`: เจอคน 3 คนและรถบัส ถูกตำแหน่ง
- **เดินตาม/ตามหา (`behavior_node`):**
  - intent `follow` / `find` (ฟิลด์ `target` = ชื่อคลาส COCO) แปลงชื่อไทยเป็นคลาส COCO ใน `vision_targets.py` (เช่น ขวดน้ำ→bottle, โทรศัพท์→cell phone)
  - **ทิศ:** จากกึ่งกลางกรอบ YOLO (`hfov_deg` 60°) ชดเชยมุมที่หุ่นหมุนไประหว่างรอ YOLO (~0.25 s)
  - **ระยะ:** "คน" ใช้ไลดาร์ในทิศนั้น (ถ้าไม่มี ประมาณจากความสูงกรอบ) ส่วนวัตถุอื่นไม่ใช้ไลดาร์ เพราะเลเซอร์อาจยิงข้ามวัตถุเล็กไปโดนผนัง จึงเข้าหาช้าๆ แล้วหยุดเมื่อกรอบสูงเกิน 45% ของภาพ, วัตถุหลุดขอบภาพตอนอยู่ตรงหน้า หรือไลดาร์เจอของข้างหน้า
  - **ตามหา:** หมุนทีละ 35° แล้วหยุด 1 s ให้ YOLO ดูภาพที่ไม่เบลอ ครบ 360° แล้วยังไม่เจอ = หาไม่เจอ
  - ส่งคำสั่งที่ `/cmd_vel_follow` (twist_mux priority 40 ต่ำกว่าคำสั่งเสียง 50) และ subscribe `/yolo/detections` เฉพาะตอนมีงาน (YOLO จึงทำงานเองแม้ไม่ได้เปิดหน้าเว็บ)
  - ยกเลิกเมื่อได้รับ `/voice/stop` หรือคำสั่งเคลื่อนที่อื่น และส่ง zero twist ทุกครั้งที่จบ
  - **ทดสอบแบบ closed-loop** ด้วย `test/sim_follow_world.py` (โลกจำลองที่มีคนเดิน, ขวดบนโต๊ะ, ผล YOLO และไลดาร์ปลอม):
    - เดินตามคนที่เดินเลี้ยว: รักษาระยะได้ ใกล้สุด 0.74 m
    - หาขวดบนโต๊ะด้านหลังหุ่น: หยุดตรงหน้า 1.0 m เยื้อง 1–2°
    - หาแมว (ไม่มีในห้อง): หมุนครบรอบแล้วตอบว่าไม่เจอ
    - สั่งหยุดหรือสั่งคำสั่งอื่นกลางคัน: หยุดหรือเปลี่ยนคำสั่งทันที
    ```bash
    # terminal 1: ros2 launch voice_control voice_control.launch.py start_camera:=false start_asr:=false
    python3 test/sim_follow_world.py /tmp/sim.csv walk 40     # terminal 2
    ros2 topic pub --once /voice/text std_msgs/String "data: 'เดินตามฉัน'"
    ```
- **rosbridge_port:** ค่าเริ่มต้น 9090 ถ้าจะรัน voice_control ชุดที่สองบนเครื่องเดียวกัน (เช่น ทดสอบ) ให้ใช้ `rosbridge_port:=9091` ไม่อย่างนั้นจะไปต่อกับ rosbridge ของชุดแรก
- **การหมุนของล้อ:** ใช้ `/joint_states` ถ้ามี ถ้าไม่มีจะคำนวณจาก inverse kinematics (ล้อ ±0.2 m, r 0.05 m)
- **เลือก topic odom:** `?odom=/topic` เช่น `?odom=/odom/unfiltered`
- **ผลทดสอบกับ Gazebo** (linorobot2 mecanum, สั่ง W → D → Q):
  - ใช้ `/odom` (ผ่าน EKF): หน้าเว็บตรงกับ `/odom` ทุกหลัก
  - ใช้ `?odom=/odom/unfiltered`: ตรงกับตำแหน่งจริงของโมเดลจาก `gz model -p` (0.4976, −0.4881, 1.7429 rad)
  - ข้อควรรู้: ใน linorobot2 ปลั๊กอิน `mecanum-drive-system` และ `odometry-publisher-system` ส่งเข้า topic `odom/unfiltered` เดียวกัน ค่าจึงสลับกันไปมา ถ้าอยากได้ค่าจริงอย่างเดียว ให้แก้ `omni_drive.urdf.xacro` ของ linorobot2 ให้ odometry-publisher ส่งไป topic อื่น
- **Preview** ทดสอบแล้วว่าตรงกับคำสั่ง: W/D/Q ได้ (0.498, −0.495, 1.561) จากค่าที่ควรได้ (0.5, −0.5, 1.571)

---

## 1. ติดตั้ง

> เครื่องนี้ไม่มี NVIDIA GPU จึงรันทุกอย่างบน CPU: Typhoon ASR (114M) ใช้เวลาโหลด ~20 วินาที และถอดเสียงประโยคสั้นได้ใน 0.3–0.7 วินาที (วัดแล้ว)
> ส่วน Whisper turbo (fallback) บน CPU ใช้เวลา ~30 วินาทีต่อประโยค จึงใช้งานจริงไม่ได้ ควรใช้เฉพาะตอนมี GPU
> ส่วน qwen3:4b บน CPU ใช้เวลาประมาณ 2–5 วินาทีต่อครั้ง และถูกเรียกเฉพาะเมื่อ keyword ไม่ match

### 1.1 แพ็กเกจ ROS

```bash
sudo apt install ros-jazzy-twist-mux openssl
```

### 1.2 Python venv สำหรับ ASR และ web server

> ⚠️ ใน PATH ของเครื่องนี้มี PlatformIO (`~/.platformio/penv/bin`) อยู่ก่อน `python3`/`colcon` ของระบบ
> จึงต้องเรียก `/usr/bin/python3` และ `/usr/bin/colcon` แบบเต็ม path

```bash
cd ~/banhrdk
/usr/bin/python3 -m venv --system-site-packages .venv   # ต้องใช้ --system-site-packages เพื่อให้เห็น rclpy
touch .venv/COLCON_IGNORE
.venv/bin/pip install --extra-index-url https://download.pytorch.org/whl/cpu \
    -r src/voice_control/requirements.txt
```

launch file จะเพิ่ม `site-packages` ของ venv เข้า `PYTHONPATH` ให้เอง (arg `venv:=...`) จึงไม่ต้อง activate venv ก่อนรัน

### 1.3 Build

```bash
cd ~/banhrdk
source /opt/ros/jazzy/setup.bash
/usr/bin/colcon build --symlink-install
source install/setup.bash
```

### 1.4 Ollama + qwen3:4b (ชั้นที่ 2 ของ intent)

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen3:4b
ollama run qwen3:4b "สวัสดี" --think=false     # ทดสอบ
```

ถ้าไม่ใช้ LLM ให้ใส่ `use_llm:=false` ตอน launch ระบบจะใช้เฉพาะ keyword

### 1.5 โมเดล ASR และ TTS

ครั้งแรกที่รัน `asr_node` จะดาวน์โหลดโมเดลจาก Hugging Face ไว้ใน `~/.cache/huggingface`:
- `typhoon-ai/typhoon-asr-realtime`: NeMo FastConformer-Transducer, 114M, CC-BY-4.0
- `typhoon-ai/typhoon-whisper-turbo` (fallback): transformers, MIT

- `facebook/mms-tts-tha` (เสียงตอบแบบออฟไลน์): VITS ขนาด ~145 MB สัญญาอนุญาต **CC-BY-NC 4.0 ห้ามใช้เชิงพาณิชย์** ส่วนตอนมีเน็ตจะใช้ gTTS แทน

ตั้ง `asr_engine:=whisper` เพื่อใช้ Whisper เป็นหลัก ถ้าโหลด Typhoon realtime ไม่ได้ ระบบจะสลับไปใช้ Whisper ให้เอง (`fallback_on_error: true`)

---

## 2. Certificate สำหรับ HTTPS

มือถือจะยอมให้หน้าเว็บใช้ไมค์ (`getUserMedia`) เฉพาะเมื่อเปิดผ่าน HTTPS

**แบบอัตโนมัติ (ค่าเริ่มต้น):** `web_server` สร้าง self-signed cert ให้ที่
`~/.config/voice_control/{cert,key}.pem` โดยใส่ IP ของเครื่องใน SAN
ถ้า IP ของ PC เปลี่ยน (เช่นย้าย WiFi) ให้ลบสองไฟล์นี้ แล้วรันใหม่เพื่อสร้าง cert ใหม่

**สร้างเองด้วย openssl:**
```bash
mkdir -p ~/.config/voice_control && cd ~/.config/voice_control
IP=$(hostname -I | awk '{print $1}')
openssl req -x509 -newkey rsa:2048 -nodes -sha256 -days 825 \
  -keyout key.pem -out cert.pem -subj "/CN=voice-control" \
  -addext "subjectAltName=DNS:localhost,IP:127.0.0.1,IP:$IP"
```

**แบบไม่มีคำเตือนบนมือถือ (mkcert):**
```bash
sudo apt install mkcert libnss3-tools
mkcert -install
cd ~/.config/voice_control
mkcert -cert-file cert.pem -key-file key.pem localhost 127.0.0.1 $(hostname -I | awk '{print $1}')
# คัดลอก "$(mkcert -CAROOT)/rootCA.pem" ไปติดตั้งบนมือถือ
# Android: Settings > Security > Encryption & credentials > Install a certificate > CA certificate
```

---

## 3. ใช้งานกับหุ่นจริง

```bash
# terminal 1: bringup ของหุ่น (ตัวที่รับ /cmd_vel)
# terminal 2:
source ~/banhrdk/install/setup.bash
ros2 launch voice_control voice_control.launch.py
```

log จะแสดง URL เช่น `เปิดจากมือถือ: https://<rdk-ip>:8443`

1. ให้มือถือกับ PC อยู่ใน WiFi เดียวกัน แล้วเปิด URL นั้นใน Chrome
2. ถ้าใช้ self-signed cert จะมีหน้าเตือน ให้กด **ขั้นสูง → ดำเนินการต่อ**
3. กดค้างปุ่ม 🎙️ แล้วพูด เช่น "เดินหน้าหนึ่งเมตร" แล้วปล่อยปุ่ม (ครั้งแรกเว็บจะขออนุญาตใช้ไมค์)
4. ปุ่ม **■ STOP** สีแดงส่ง `/voice/stop` ตรงไปที่ executor โดยไม่ผ่าน ASR/LLM
5. ทดสอบบนคอม: กด Space ค้างเพื่อพูด หรือกด Esc เพื่อหยุด

> **twist_mux:** ให้ teleop ส่งเข้า `cmd_vel_key` / `cmd_vel_joy` ส่วน Nav2 ที่ nav_node เปิดจะส่งเข้า `cmd_vel_auto` ให้เอง (ดูหัวข้อ 4.1)
> (ดู `config/twist_mux.yaml`) จะได้แย่งการควบคุมจากเสียงได้เสมอ
> ถ้ายังไม่ได้ติดตั้ง twist_mux ให้ใช้ `use_twist_mux:=false` executor จะส่งตรงไปที่ `cmd_vel_out` (ค่าเริ่มต้น `/cmd_vel`)
>
> **ล็อกฉุกเฉิน:** `ros2 topic pub --once /e_stop std_msgs/Bool "data: true"` (ปลดล็อกด้วย `false`)

---

## 4. ทดสอบใน Gazebo

ใช้ linorobot2 (ที่ `~/Downloads/linorobot2-jazzy`) แบบ mecanum:

```bash
# ครั้งแรก: build linorobot2 ใน workspace แยก
mkdir -p ~/lino_ws/src && cp -r ~/Downloads/linorobot2-jazzy ~/lino_ws/src/linorobot2
cd ~/lino_ws && source /opt/ros/jazzy/setup.bash
rosdep install --from-paths src -i -y && /usr/bin/colcon build --symlink-install

# terminal 1: Gazebo
source ~/lino_ws/install/setup.bash
export LINOROBOT2_BASE=mecanum
ros2 launch linorobot2_gazebo gazebo.launch.py

# terminal 2: voice_control (ใช้เวลาจาก /clock ของ Gazebo)
source ~/banhrdk/install/setup.bash
ros2 launch voice_control voice_control.launch.py use_sim:=true
```

**ทดสอบทีละชั้นโดยยังไม่ต้องใช้ไมค์หรือ ASR:**

```bash
# executor + keyword อย่างเดียว
ros2 launch voice_control voice_control.launch.py use_sim:=true start_asr:=false start_web:=false use_llm:=false

# ป้อนข้อความแทนเสียง
ros2 topic pub --once /voice/text std_msgs/String "data: 'เดินหน้าหนึ่งเมตร'"
ros2 topic pub --once /voice/text std_msgs/String "data: 'สไลด์ซ้าย 50 เซน'"
ros2 topic pub --once /voice/text std_msgs/String "data: 'หมุนขวาเก้าสิบองศา'"
ros2 topic pub --once /voice/text std_msgs/String "data: 'เต้น'"
ros2 topic pub --once /voice/stop std_msgs/Empty "{}"

# ดูผล
ros2 topic echo /voice/intent
ros2 topic echo /voice/status
ros2 topic echo /cmd_vel_voice
ros2 topic echo /odom --field pose.pose.position    # ระยะที่หุ่นเคลื่อนที่จริง (open-loop)
```

---

## 4.1 สร้างแผนที่ / เดินอัตโนมัติ (nav_node)

`nav_node` คุยกับหน้าเว็บผ่าน rosbridge: รับ `/nav/cmd` (String JSON) และส่ง `/nav/state` (latched) กับ `/nav/odom_in_map` (map→odom)
ตามโหมดที่เลือก มันจะรัน `nav_stack.launch.py` เป็น process group แยกต่างหาก:

| โหมด | รันอะไร |
|---|---|
| `mapping` | slam_toolbox (online async) + Nav2 `navigation_launch.py` |
| `navigation` | Nav2 `bringup_launch.py` (map_server + AMCL + Nav2) พร้อมแผนที่จาก `maps_dir` |

- ทางออกของ Nav2 (`collision_monitor`) ถูก rewrite ให้ไปที่ `/cmd_vel_auto` แล้วเข้า twist_mux ที่ priority 10 (ต่ำสุด)
  ห้ามใช้ `cmd_vel_nav` เพราะเป็น topic ภายในของ Nav2 (controller → velocity_smoother)
- `default_server_timeout` ของ bt_navigator ถูกตั้งเป็น 200 ms (ในไฟล์เดิมเป็น 20 ms ซึ่งบนเครื่องนี้ทำให้ Nav2 ยกเลิกเป้าหมายเอง)
- ถ้า Nav2 ยังไม่ active ภายใน `start_timeout` (45 s) nav_node จะเปิดใหม่ให้ 1 ครั้ง
  (บางครั้ง Fast DDS ค้างที่ "failed to send response to /controller_server/change_state")
- ถ้าพารามิเตอร์ไม่ระบุ จะใช้ `lulugang_navigation/config/{nav2_params,slam}.yaml` ถ้ามี ไม่งั้นใช้ค่าเริ่มต้นของ nav2_bringup / slam_toolbox
- ทดสอบใน `use_sim:=true` ได้ (ส่ง `use_sim_time` ให้ Nav2 ด้วย)
- ปิดเฉพาะส่วนนี้: `start_nav:=false`

```bash
# สั่งจาก terminal (เหมือนที่หน้าเว็บทำ)
ros2 topic pub -w 1 --once /nav/cmd std_msgs/msg/String "{data: '{\"op\":\"mode\",\"mode\":\"mapping\"}'}"
ros2 topic pub -w 1 --once /nav/cmd std_msgs/msg/String "{data: '{\"op\":\"goal\",\"x\":1.0,\"y\":0.5,\"yaw\":0}'}"
ros2 topic echo /nav/state --field data
```
op ที่ใช้ได้: `mode`, `save_map`, `delete_map`, `goal`, `goto`, `cancel`, `initial_pose`, `save_waypoint`, `delete_waypoint` (รายละเอียดอยู่ใน docstring ของ `nav_node.py`)

> lidar ใน `lulugang_gazebo/models/lulugang/model.sdf` ใช้ `type='lidar'` ซึ่ง Gazebo 8 ไม่รองรับ ("Sensor type LIDAR not supported yet")
> ซิมจึงไม่มี `/scan` ถ้าจะใช้ SLAM ใน Gazebo ต้องเปลี่ยนเป็น `gpu_lidar` (และต้องเรนเดอร์ได้) แล้ว bridge `/scan` กับ `/clock` ด้วย

## 5. คำสั่งที่ keyword parser รู้จัก

| ตัวอย่างคำพูด | intent |
|---|---|
| หยุด · เบรก · ยกเลิก · stop | `stop` (ไม่ผ่าน LLM) |
| ไปข้างหน้า 1 เมตร · เดินหน้าสามสิบเซน · ถอยหลังครึ่งเมตร | `move` forward/backward |
| สไลด์ซ้าย · เลื่อนไปทางขวา 50 ซม. · ไปทางซ้ายสองเมตร · ขวา 1 เมตร | `strafe` (ใช้ linear.y) |
| เฉียงขวาไปข้างหน้า · ถอยหลังเฉียงซ้าย 1 เมตร | `diagonal` |
| หมุน 90 องศา · หมุนขวาเก้าสิบองศา · เลี้ยวซ้าย · หันหลัง · หมุนรอบตัวสองรอบ | `rotate` (ซ้าย = ทวนเข็ม) |
| เต้น · ส่าย · เต้นสี่เหลี่ยม · เต้นวงกลม · ก้าวข้าง | `dance` (ตาม `config/dances.yaml`) |
| …ช้าๆ · …เร็วๆ · ความเร็ว 0.2 | ปรับ `speed` |

- รองรับตัวเลขทั้งแบบคำไทย (หนึ่งร้อยแปดสิบ, ศูนย์จุดห้า, หนึ่งเมตรครึ่ง), เลขไทย (๙๐) และเลขอารบิก
- คำว่า "ซ้าย" หรือ "ขวา" ที่ไม่มี "หมุน/เลี้ยว/หัน" นำหน้า หมายถึงสไลด์ไปด้านข้าง (หุ่นแมคคานัม) ถ้าจะให้หมุน ต้องพูดว่า "หมุนซ้าย" หรือ "เลี้ยวซ้าย"
- ถ้าไม่ระบุระยะใช้ 0.5 m และถ้าไม่ระบุมุมใช้ 90° (ตั้งได้ใน `voice_control.yaml`)
- ประโยคที่ไม่ match จะถูกส่งให้ `qwen3:4b` (`format: json`, timeout 5 s) และผลที่ได้ต้องผ่าน `validate_intent` ก่อน ไม่อย่างนั้นจะตอบว่า "ไม่เข้าใจคำสั่ง"

## 6. Safety

- ทั้ง "หยุด" และปุ่ม STOP ไม่ผ่าน LLM: ปุ่ม STOP ส่ง `/voice/stop` จากเว็บโดยตรง ส่วนคำพูด "หยุด" ถูกจับที่ keyword ชั้นแรก ทั้งสองแบบส่ง zero twist ทันที
- จำกัดความเร็ว `max_linear` 0.3 m/s (ขนาดเวกเตอร์ vx,vy) และ `max_angular` 1.0 rad/s
- จำกัดระยะ `max_distance` 3 m, มุม `max_angle` 720° และเวลา `max_action_time` 20 s ต่อคำสั่ง
- ส่ง zero twist 3 ครั้งเมื่อคำสั่งจบ, เมื่อ error และเมื่อปิด node
- คำสั่งใหม่ยกเลิกคำสั่งเก่าทันที ถ้าผล LLM ของประโยคเก่ามาถึงทีหลัง จะถูกทิ้ง
- ตอนว่าง executor ไม่ publish อะไร twist_mux จึงปล่อยให้แหล่งอื่น (เช่น Nav2) ควบคุมต่อได้
- การเคลื่อนที่เป็นแบบ **open-loop ตามเวลา** ระยะจริงจึงคลาดได้ตามการลื่นของล้อ (โดยเฉพาะล้อแมคคานัมตอนสไลด์)

## 7. Unit test

```bash
cd ~/banhrdk/src/voice_control
/usr/bin/python3 -m pytest -q test      # 112 ข้อ: keyword parser, เลขไทยทั้งสองทิศ, motion plan, LLM (mock)
```

## 8. แก้ปัญหา

| อาการ | วิธีแก้ |
|---|---|
| มือถือเปิดเว็บไม่ได้ | ตรวจว่าอยู่ WiFi เดียวกัน, เปิด firewall: `sudo ufw allow 8443/tcp` |
| "เปิดไมค์ไม่ได้: ต้องเปิดผ่าน HTTPS" | ต้องใช้ `https://` ไม่ใช่ `http://` |
| ASR ค้างที่ "กำลังโหลด" | ครั้งแรกต้องดาวน์โหลดโมเดล ดู log ของ `asr_node` |
| LLM timeout บ่อย | เพิ่ม `llm_timeout` หรือใช้ `ollama ps` ดูว่าโมเดลยังโหลดอยู่ในหน่วยความจำ (`keep_alive: 30m`) |
| `No module named aiohttp` | ยังไม่ได้ติดตั้ง requirements ลง `~/banhrdk/.venv` หรือ venv อยู่ที่อื่น ให้ใส่ `venv:=/path/to/venv` |

> 🌐 คำสั่งเสียงภาษาอังกฤษ / จีน (พร้อมคำอ่านภาษาไทย): ดู [README_MULTILANG.md](README_MULTILANG.md)
