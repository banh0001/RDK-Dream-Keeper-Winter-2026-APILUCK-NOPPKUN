# Architecture (Stage 3, as built)

This page shows the system as it runs on 2026-12-11. The Stage 2 design document is [stage2-build/docs/ARCHITECTURE.md](../../stage2-build/docs/ARCHITECTURE.md). Section 6 lists what changed since then.

## 1. Overview

```mermaid
flowchart LR
  subgraph PHONE["Phone browser"]
    MIC["Hold-to-talk mic"]
    UI["Web UI: camera · map · 3D · RDK tab · STOP"]
  end
  subgraph PC["Host PC (ROS 2 Jazzy)"]
    WEB["web_server (HTTPS/WSS 8443)"]
    ASR["asr_node: Typhoon ASR (TH) / Whisper-small int8 (EN, ZH)"]
    INT["intent_node: i18n → keyword parser → LLM agent"]
    EXE["executor_node (motion primitives)"]
    BEH["behavior_node (follow / find)"]
    NAV["nav_node → SLAM Toolbox / Nav2 (MPPI)"]
    MEM["object_memory_node (objects on the map)"]
    TTS["tts_node (gTTS / MMS)"]
    MUX["twist_mux + e_stop lock"]
  end
  subgraph RDK["RDK X5"]
    CAM["Astra Pro RGB 640×480"]
    BPU["yolo_bpu_server: YOLO11n INT8 on BPU"]
    REL["yolo_relay: + LiDAR range"]
    LID["sllidar_node /scan"]
    EKF["ekf_filter_node /odom"]
    AG["micro-ROS agent"]
    MON["rdk_monitor /rdk/status"]
  end
  subgraph ESP["ESP32"]
    FW["IK + 4× PID 50 Hz · 200 ms watchdog"]
  end
  MIC --> WEB --> ASR --> INT
  INT --> EXE --> MUX
  INT --> BEH --> MUX
  INT --> NAV --> MUX
  MUX -->|/cmd_vel| AG --> FW
  FW -->|odom/unfiltered, imu| AG --> EKF
  CAM --> BPU -->|UDP 5600/5601| REL -->|/yolo/detections| BEH
  REL --> MEM --> NAV
  LID --> REL
  LID --> NAV
  EKF --> NAV
  INT --> TTS --> WEB --> UI
  MON --> WEB
```

## 2. Where each workload runs

| Workload | Runs on | Load (measured 2026-12-11) |
|---|---|---|
| YOLO11n detect, INT8 | **RDK X5 BPU** (pre/post-processing on the RDK X5 CPU) | 23.5 ms/frame, 18.9 FPS |
| Camera capture and JPEG stream | RDK X5 CPU | — |
| LiDAR driver, EKF, micro-ROS agent, telemetry | RDK X5 CPU, in Docker | Whole board **34 % CPU, 68–70 °C** |
| SLAM Toolbox, Nav2 (MPPI), costmaps | PC | — |
| Thai ASR (Typhoon, 114 M), EN/ZH ASR (Whisper-small int8) | PC CPU | Thai 0.3–0.7 s · EN/ZH ≈ 4–5 s per sentence |
| LLM agent with robot tools | Typhoon API (cloud) | 2–12.6 s per reply |
| Mecanum IK, wheel PID, watchdog | ESP32 | 50 Hz |

**Why this split.** The BPU is used for vision because it is about 50× faster than the RDK X5 CPU for YOLO11n (112.7 vs 2.3 FPS). That leaves the CPU free for the robot runtime. Nav2, SLAM and speech models run on the PC, which has more RAM and CPU. They can move to the RDK X5 later (Stage 2 cut list, P3).

## 3. Voice → action paths

| Spoken | Path |
|---|---|
| "หยุด" / "stop" / "停", or the ■ button | `/voice/stop` goes straight to the executor, the behaviours and Nav2 cancel. It skips the LLM. |
| "เดินหน้า 1 เมตร" (forward 1 m) | keyword parser → `/voice/intent` → executor (odometry-closed motion primitive) → `cmd_vel_voice` |
| "ตรงนี้คือโต๊ะ" / "ไปโต๊ะ" (this is the table / go to the table) | `nav_voice.decide()` → `/nav/cmd` → `nav_node`: save the waypoint or send `NavigateToPose`. Ambiguous names make the robot ask first. |
| **"ไปหาเก้าอี้"** (go to the chair) | intent `find` → see the next table |
| "เห็นอะไรบ้าง" (what do you see) | Latest `/yolo/detections` (class, distance, left/right) → Thai sentence → TTS |
| Free-form chat | LLM agent (Typhoon) with tools: move, navigate, look, remember |
| English / Chinese | `i18n.to_thai()` turns the sentence into canonical Thai, then the same parsers run. Replies are translated back. |

What happens on **"ไปหาเก้าอี้"**:

| Situation | Action |
|---|---|
| The chair is already in `object_memory` and Nav2 is ready | `nav_node goto_object`: Nav2 drives to a pose 0.7 m from the remembered chair. Then `behavior_node` (find) closes in with the camera. |
| The chair is not known yet | `behavior_node` rotates and searches with YOLO, then approaches it |

## 4. Multi-sensor timing and fusion

| Fusion | How it is timed | Effect |
|---|---|---|
| **Wheel odometry + IMU → EKF** | `robot_localization`, 30 Hz, 2D mode. Fuses odometry velocities (~40 Hz) and the IMU yaw rate (`imu0_differential: true`). Uses the message `header.stamp`. | `/odom` at ~30 Hz |
| **YOLO box + LiDAR → object distance** (`yolo_relay`) | Each detection is matched with the **latest** `/scan`, not interpolated in time. If the newest scan is **older than 1.0 s**, the LiDAR is not used and the distance comes from object size instead. The detection is stamped when it reaches ROS, about 25 ms after capture. | LiDAR runs at 5.6–10 Hz, so the image–scan offset is up to ~180 ms. At 0.25 m/s that is ≤ 4.5 cm. **While turning at 1 rad/s, the bearing can be off by up to ~10°.** |
| **Detections → map** (`object_memory_node`) | Looks up TF `map → base_footprint` at the detection stamp. If that TF is not available within 50 ms, it uses the latest TF instead. Only active while the robot is localised (SLAM or Nav2 ready). Repeated sightings are merged by class and distance. | Objects stored in `<map>.objects.json` |
| **Scan → SLAM / Nav2** | Standard ROS 2 TF with `message_filters` in SLAM Toolbox and Nav2 | — |

Improvements planned after Stage 3:
- stamp detections with the camera capture time (the BPU server already sends it);
- pick the scan closest in time instead of the latest one.

## 5. Process and network layout

- **RDK X5:**
  - one Docker container (`lulugang:jazzy`, `--net=host`) runs the ROS nodes;
  - `yolo_bpu_server.py` runs on the host, because `hbm_runtime` is only installed there;
  - the two talk over localhost UDP.
- **PC ↔ RDK X5:**
  - Fast DDS over Wi-Fi, domain 0;
  - board → PC traffic is about 6.4 Mbit/s, mostly the 10 Hz JPEG stream.
- **Phone ↔ PC:**
  - a single HTTPS/WSS port, 8443;
  - rosbridge is proxied inside `web_server`, so it is not exposed on the network.

## 6. Changes since the Stage 2 design

| Change | Why |
|---|---|
| CPU governor `performance` at startup | The BPU benchmark doubled (54.7 → 112.7 FPS), because the CPU-side operations no longer wait for the frequency to ramp up |
| `yolo_bpu_server --max-fps 30` (was 15) | 15 Hz throttling on a 30 fps camera actually gave only 10 FPS (66.7 ms throttle against 2 × 33.3 ms frames). Now 18.9 FPS. |
| PC `yolo_node` stays idle while the RDK X5 publishes detections | It was pulling a second camera stream over Wi-Fi during mapping and mixing CPU results with BPU results |
| **Object-goal navigation** ("go to the chair") | More natural than marking places by hand. It uses the BPU detections, LiDAR range, object memory and Nav2 together. |
| **Thai + English + Chinese** | Language picker on the web page. Whisper-small int8 for EN/ZH. Replies come back in the same language. |
| Nav2 `xy_goal_tolerance` 0.25 → 0.15 m | More precise arrival (simulator error was 0.23 m) |
| Voice navigation asks before driving when unsure | Safety: never guess between similar place names |
