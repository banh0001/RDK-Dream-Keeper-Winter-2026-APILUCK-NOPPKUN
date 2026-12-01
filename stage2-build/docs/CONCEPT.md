# LULUGANG MECANUM — Concept & Application Design (Challenge 1)

| Field | Value |
|---|---|
| Document | `docs/CONCEPT.md` |
| Version | 1.1 |
| Date | 2026-12-02 |
| Stage | Robotics Dream Keeper Challenge — Stage 2 (Build Challenge) |
| Stage 3 demo | 2026-12-10 |

---

## 1. One-line pitch

**LULU (ลูลู่)** is a 4-wheel mecanum service robot that understands **spoken Thai**. Users talk to it through **their own smartphone** (no app install). It can drive to named places on a saved map with **Nav2**. It **sees and measures** people and objects using YOLO on the **RDK X5 BPU** fused with **2D LiDAR**.

---

## 2. Scenario

| Aspect | Description |
|---|---|
| Environment | Indoor: lab / classroom / home-like rooms with flat floor (tile, laminate, thin carpet). Furniture, chairs, people walking. |
| Operating area | Single floor, ~5 × 8 m mapped area, 2–4 named places (e.g. "kitchen" / ห้องครัว, "door" / ประตู, "desk" / โต๊ะ). |
| Lighting | Normal indoor lighting (≈150–500 lux). No direct sunlight on the camera. |
| Network | Robot (RDK X5) and host PC on the same Wi-Fi network / phone hotspot. The smartphone connects to the web UI over HTTPS. Cloud speech/LLM needs Internet. A keyword parser keeps working offline. |
| Speed / safety | Max wheel speed is limited in firmware to 48 RPM (60 RPM motor × 0.8), which is ≈ **0.25 m/s** with 100 mm wheels. The STOP button and the spoken word "หยุด" (stop) always override everything else (twist_mux priority + e-stop lock). |
| Latency budget | From the end of the spoken command to the robot starting to move: ≤ 2.5 s (keyword path) / ≤ 4.0 s (LLM path). Perception at ≥ 9 FPS. |
| Constraints | One RDK X5, battery powered. Heavy, non-real-time AI (ASR, LLM, TTS, Nav2/SLAM) is offloaded to a host PC and the cloud. Real-time motor control stays on the ESP32. |

### Demo story (Stage 3, 2026-12-10)

1. The user opens `https://<pc-ip>:8443` on a phone. A live 3D twin of LULU appears, with camera, LiDAR and an **RDK X5** telemetry tab.
2. The user holds the mic button and says **"สวัสดีลูลู่"** ("hello LULU"). LULU answers in Thai voice and performs a greeting gesture.
3. The user asks **"เห็นอะไรบ้าง"** ("what do you see?"). LULU answers from the real camera: *"I see 1 person straight ahead, 1.8 metres away, and a chair on the left."*
4. The user says **"ไปห้องครัว"** ("go to the kitchen"). Nav2 drives to the saved waypoint and avoids obstacles. Progress is shown on the web map.
5. The user says **"หยุด"** ("stop") mid-route. The robot stops in < 0.5 s.
6. Throughout, the RDK X5 tab shows BPU/CPU load, temperature, YOLO FPS and sensor rates live.

---

## 3. Users and interaction

| User | Benefit | Main interaction mode |
|---|---|---|
| Thai-speaking non-technical users (visitors, elderly, students) | Control a robot with natural Thai speech. No keyboard, joystick or ROS knowledge needed. | Push-to-talk on their **own smartphone browser**. The robot replies by voice (played on the phone) and with text. |
| Lab staff / operator | Build maps, save named places, monitor the robot's health. | Web UI tabs: Voice · Map/Navigation · RDK X5 telemetry. Keyboard shortcuts (WASD, X = stop). |
| Developer (me) | A measurable, debuggable pipeline. | ROS 2 topics, `/rdk/status`, logs, saved utterance WAVs for ASR debugging. |

---

## 4. Core AI capabilities

| Layer | Capability | Implementation | Runs on |
|---|---|---|---|
| **Perception — vision** | Detect 80 COCO classes (person, chair, bottle, …) with Thai names | YOLO11n, 640×640, NV12, quantised `.bin`, `hbm_runtime` | **RDK X5 BPU** |
| **Perception — range** | Metric distance and bearing to each detection | Camera bearing + LiDAR points in the bbox angular span. Fallback: class-size prior (pinhole model). | RDK X5 CPU |
| **Perception — space** | 2D occupancy map, localisation | SLAM Toolbox (mapping), AMCL + map server (navigation) | Host PC |
| **State estimation** | Fused odometry | robot_localization EKF (wheel odometry + MPU6050 IMU), 50 Hz | RDK X5 CPU |
| **Speech in** | Thai speech → text | Typhoon ASR (cloud) from 16 kHz PCM streamed by the phone | Cloud (via PC) |
| **Understanding / decision** | Text → intent / tool calls | 1) Fast Thai keyword parser (offline). 2) LLM agent (Typhoon, OpenAI-compatible function calling) with tools: `move_robot`, `go_to_place`, `look_around`, `where_is`, `track_object`, `express`, `stop_robot`. | PC + cloud |
| **Planning** | Global/local path planning, recovery | Nav2: NavFn planner + MPPI controller (20 Hz) + behaviours | Host PC |
| **Speech out** | Thai TTS | gTTS (online) with MMS-TTS-tha (offline) fallback, WAV streamed to the phone | PC |
| **Actuation** | Mecanum inverse kinematics + 4× PID wheel speed control | ESP32 micro-ROS firmware, 50 Hz control loop, MD10C PWM 8 kHz | ESP32 |

---

## 5. Innovation / differentiation (vs. a stock demo)

| Stock demo | LULU |
|---|---|
| YOLO draws boxes on a video stream | Detections are **grounded in metres**: BPU detection is fused with LiDAR, so the robot can say *how far* each person/object is. The LLM must call `look_around` and answer only from real sensor data ("no guessing" rule in the system prompt). |
| English voice commands, or none | **Thai** speech end-to-end: ASR, intent parsing, Thai number words ("หนึ่งเมตร" = one metre), Thai TTS and Thai object names. Male polite particle enforced ("ครับ"). |
| Dedicated microphone / laptop UI | **Any smartphone is the microphone and the dashboard**. HTTPS web app with push-to-talk, a 3D digital twin (URDF), camera + YOLO overlay, LiDAR view, map/navigation tab and live RDK X5 telemetry. |
| Single control source | **Safe arbitration**: twist_mux priorities (joystick > keyboard > voice > follow > Nav2) plus an e-stop lock. "หยุด" (stop) always wins. |
| LLM only, so slow and fragile | **Hybrid understanding**: a deterministic keyword parser handles common motion commands instantly and offline. The LLM is used only for open-ended conversation and multi-step requests. Gestures are generated even when the LLM forgets to call a tool. |
| Single computer | **Heterogeneous compute split**: BPU (vision), RDK CPU (sensor fusion, bridge), ESP32 (hard real-time), PC (Nav2/SLAM, voice), cloud (ASR/LLM). Each is measured live on the web dashboard. |

---

## 6. Measurable goals (acceptance criteria for Stage 3)

All metrics are measured on the real robot in the demo area. "Baseline" values were already measured during bring-up on 2026-11/12.

| # | Metric | Target | Baseline (measured) | How it is measured |
|---|---|---|---|---|
| G1 | YOLO11n throughput on BPU | **≥ 9 FPS** | 9.6 FPS | `/rdk/status` → `yolo.fps` (3 s window) |
| G2 | YOLO inference latency per frame | **≤ 40 ms** | 26–35 ms | `ms` field from `yolo_bpu_server.py` |
| G3 | Object distance error (LiDAR source), 0.5–3 m | **≤ 10 cm** (mean abs.) | TBD (calibration on 2026-12-02) | Person/box at taped distances 0.5 / 1 / 2 / 3 m, 10 samples each |
| G4 | Person detection recall, 0.5–4 m, facing robot | **≥ 90 %** | TBD | 50 frames per distance, manual count |
| G5 | Voice → motion latency (button release → `/cmd_vel` ≠ 0), keyword path | **≤ 2.5 s** (p90) | TBD | Timestamps from web_server and `/cmd_vel` echo, 20 trials |
| G6 | Voice → motion latency, LLM path | **≤ 4.0 s** (p90) | TBD | Same, 10 trials |
| G7 | Thai command recognition (ASR + intent) on a fixed 20-command test set, quiet room | **≥ 80 %** correct intents | TBD | Scripted test set, read 1× each by the operator |
| G8 | Voice navigation to a saved place ("ไปห้องครัว") | **≥ 80 %** success (8/10) | TBD | Success = arrives within 0.25 m / 0.25 rad (Nav2 goal tolerance) without manual help |
| G9 | Stop latency ("หยุด" or STOP button → wheels stopped) | **≤ 0.5 s** (button), **≤ 2.5 s** (spoken) | TBD | Video frame count, 10 trials |
| G10 | Sensor stream health during the demo | `/odom` ≥ 30 Hz, `/scan` ≥ 5 Hz, no dropouts > 1 s | `/odom` ≈ 40 Hz, `/scan` ≈ 10 Hz | `/rdk/status` → `topics` |
| G11 | RDK X5 resource budget during the full demo | CPU ≤ 60 % avg, SoC temp ≤ 75 °C | CPU ≈ 13 % idle-with-agent, 57 °C idle | `/rdk/status` → `cpu.total`, `temp.cpu` |
| G12 | Continuous run time on battery | **≥ 30 min** demo without reboot | TBD | Stopwatch during rehearsal |

---

## 7. Out of scope for Stage 3 (explicitly cut)

- Depth image from the Astra Pro depth sensor. The board's OpenNI2 (Debian) does not enumerate the Orbbec device, and the Orbbec SDK would need to be installed. Distance comes from LiDAR fusion instead.
- Running Nav2/SLAM on the RDK X5 itself (they stay on the host PC for Stage 3).
- On-device (offline) Thai ASR / LLM.
- Multi-floor maps, outdoor operation, battery monitoring.

---

## Change log

| Version | Date | Change |
|---|---|---|
| 1.0 | 2026-12-01 | First version |
| 1.1 | 2026-12-02 | G7 target aligned with PROPOSAL.md (≥ 80 %) |
