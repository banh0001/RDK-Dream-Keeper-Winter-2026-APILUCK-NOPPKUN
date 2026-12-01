# LULUGANG MECANUM — AI System Architecture (Challenge 2)

| Field | Value |
|---|---|
| Document | `docs/ARCHITECTURE.md` |
| Version | 1.1 |
| Date | 2026-12-02 |
| ROS 2 distro | **Jazzy** on all ROS nodes. On the RDK X5 (host Ubuntu 22.04 + ROS 2 Humble), Jazzy runs inside Docker (`lulugang:jazzy`, `--net=host`). The host PC runs Ubuntu 24.04 + Jazzy natively. ESP32 micro-ROS firmware is built for Jazzy. |
| DDS | Fast DDS, `ROS_DOMAIN_ID=0`, UDP only (shared memory disabled in the container) |

> Status legend used below: **✅ working** (verified on the robot) · **🟡 implemented, field test pending** · **⬜ planned**

---

## 1. Hardware topology

```mermaid
%%{init: {'theme':'base','themeVariables':{'fontSize':'16px','fontFamily':'Arial, Helvetica, sans-serif','primaryColor':'#E3F2FD','primaryTextColor':'#1F2A44','primaryBorderColor':'#1565C0','lineColor':'#7A869A','textColor':'#1F2A44','titleColor':'#1F2A44','edgeLabelBackground':'#FFFFFF','clusterBkg':'#F5F7FA','clusterBorder':'#7A869A'}}}%%
flowchart LR
  subgraph ROBOT["LULU robot (on board)"]
    direction LR
    BAT["Li-ion 12 V x2"] --> BUCK["Buck 5 V / 5 A"]
    BUCK --> RDK["RDK X5<br/>8x Cortex-A55 + BPU"]
    BAT --> MD["4x Cytron MD10C"]
    ESP["ESP32<br/>micro-ROS firmware"] -- "PWM 8 kHz + DIR" --> MD
    MD --> MOT["4x IG32E-100K motors<br/>+ encoders"]
    MOT -- "quadrature A/B" --> ESP
    IMU["MPU6050"] -- "I2C SDA21/SCL22" --> ESP
    ESP -- "USB-UART CP2102<br/>921600 baud" --> RDK
    LID["RPLidar A1"] -- "USB-UART CP2102<br/>115200 baud" --> RDK
    CAM["Orbbec Astra Pro<br/>RGB UVC 640x480"] -- "USB 2.0" --> RDK
  end
  RDK <-->|"Wi-Fi, ROS 2 DDS"| PC["Host PC<br/>Ubuntu 24.04, ROS 2 Jazzy"]
  PHONE["Smartphone browser<br/>mic + speaker + UI"] <-->|"HTTPS / WSS :8443"| PC
  PC <-->|"HTTPS"| CLOUD["Typhoon API<br/>ASR + LLM"]

  classDef sen fill:#BBDEFB,stroke:#1565C0,stroke-width:2px,color:#1F2A44
  classDef ai  fill:#E1BEE7,stroke:#6A1B9A,stroke-width:2px,color:#1F2A44
  classDef pln fill:#FFE0B2,stroke:#E65100,stroke-width:2px,color:#1F2A44
  classDef act fill:#C8E6C9,stroke:#2E7D32,stroke-width:2px,color:#1F2A44
  classDef pwr fill:#FFF59D,stroke:#F9A825,stroke-width:2px,color:#1F2A44
  classDef ext fill:#B2EBF2,stroke:#00838F,stroke-width:2px,color:#1F2A44
  class BAT,BUCK pwr
  class RDK ai
  class ESP,MD,MOT act
  class IMU,LID,CAM sen
  class PC,PHONE,CLOUD ext
  style ROBOT fill:#F5F7FA,stroke:#7A869A,color:#1F2A44,stroke-width:2px
  linkStyle default stroke:#7A869A,stroke-width:2px
```

PNG export: [images/hardware_topology.png](images/hardware_topology.png)

---

## 2. System flow (sensors → AI → planning/state → actuators)

```mermaid
%%{init: {'theme':'base','themeVariables':{'fontSize':'16px','fontFamily':'Arial, Helvetica, sans-serif','primaryColor':'#E3F2FD','primaryTextColor':'#1F2A44','primaryBorderColor':'#1565C0','lineColor':'#7A869A','textColor':'#1F2A44','titleColor':'#1F2A44','edgeLabelBackground':'#FFFFFF','clusterBkg':'#F5F7FA','clusterBorder':'#7A869A'}}}%%
flowchart LR
  subgraph S["Sensors"]
    MIC["Phone mic<br/>16 kHz PCM"]
    RGB["Astra Pro RGB"]
    LIDAR["RPLidar A1"]
    ENC["Wheel encoders"]
    IMU2["MPU6050 IMU"]
  end

  subgraph AI["AI / Perception"]
    ASR["Thai ASR<br/>Typhoon (cloud)"]
    KW["Keyword parser<br/>(offline, fast)"]
    LLM["LLM agent + tools<br/>Typhoon (cloud)"]
    YOLO["YOLO11n<br/>RDK X5 BPU"]
    RANGE["Camera + LiDAR<br/>range fusion"]
    EKF["EKF<br/>robot_localization"]
    SLAM["SLAM Toolbox / AMCL"]
  end

  subgraph P["Planning / State"]
    INTENT["intent_node<br/>dialogue state"]
    NAV["nav_node + Nav2<br/>NavFn + MPPI"]
    BEH["executor / behavior<br/>motion primitives"]
    MUX["twist_mux<br/>priority + e-stop"]
  end

  subgraph A["Actuators / Output"]
    FW["ESP32: IK + 4x PID<br/>50 Hz"]
    WHEELS["4x mecanum wheels"]
    TTS["Thai TTS → phone speaker"]
    UI["Web UI: 3D twin,<br/>camera, map, RDK tab"]
  end

  MIC --> ASR --> KW --> INTENT
  KW -. "not matched" .-> LLM --> INTENT
  RGB --> YOLO --> RANGE
  LIDAR --> RANGE
  RANGE -- "/yolo/detections" --> INTENT
  LIDAR --> SLAM
  ENC --> EKF
  IMU2 --> EKF
  EKF --> SLAM
  EKF --> NAV
  SLAM --> NAV
  INTENT -- "/nav/cmd goto" --> NAV
  INTENT -- "/voice/intent" --> BEH
  NAV -- "cmd_vel_auto" --> MUX
  BEH -- "cmd_vel_voice / follow" --> MUX
  MUX -- "/cmd_vel" --> FW --> WHEELS
  INTENT -- "/voice/reply" --> TTS
  RANGE --> UI
  NAV --> UI

  classDef sen fill:#BBDEFB,stroke:#1565C0,stroke-width:2px,color:#1F2A44
  classDef ai  fill:#E1BEE7,stroke:#6A1B9A,stroke-width:2px,color:#1F2A44
  classDef pln fill:#FFE0B2,stroke:#E65100,stroke-width:2px,color:#1F2A44
  classDef act fill:#C8E6C9,stroke:#2E7D32,stroke-width:2px,color:#1F2A44
  classDef pwr fill:#FFF59D,stroke:#F9A825,stroke-width:2px,color:#1F2A44
  classDef ext fill:#B2EBF2,stroke:#00838F,stroke-width:2px,color:#1F2A44
  class MIC,RGB,LIDAR,ENC,IMU2 sen
  class ASR,KW,LLM,YOLO,RANGE,EKF,SLAM ai
  class INTENT,NAV,BEH,MUX pln
  class FW,WHEELS,TTS,UI act
  style S fill:#E3F2FD,stroke:#1565C0,color:#0D47A1,stroke-width:2px
  style AI fill:#F3E5F5,stroke:#6A1B9A,color:#4A148C,stroke-width:2px
  style P fill:#FFF3E0,stroke:#E65100,color:#BF360C,stroke-width:2px
  style A fill:#E8F5E9,stroke:#2E7D32,color:#1B5E20,stroke-width:2px
  linkStyle default stroke:#7A869A,stroke-width:2px
```

PNG export: [images/system_flow_detailed.png](images/system_flow_detailed.png)

**Control loop timing (end to end):**

| Loop | Path | Rate | Budget |
|---|---|---|---|
| Wheel speed | encoder → PID → PWM (ESP32) | 50 Hz | 20 ms, hard real-time |
| Odometry | ESP32 → agent → EKF → `/odom` + TF | ~40 Hz measured (EKF configured at 50 Hz) | < 30 ms latency |
| Local control | Nav2 MPPI → twist_mux → ESP32 | 20 Hz | 50 ms |
| Perception | camera → BPU → fusion → `/yolo/detections` | ~10 Hz | ≤ 100 ms camera-to-topic |
| Voice | phone → ASR → intent → motion | per utterance | ≤ 2.5 s (keyword) / ≤ 4 s (LLM) |
| Telemetry | `/rdk/status` → web | 1 Hz | best effort |

---

## 3. Module design

| # | Module | Responsibility | Inputs | Outputs | Failure modes → handling | Status |
|---|---|---|---|---|---|---|
| M1 | **ESP32 firmware** (`lulu_robot_base_node`) | Mecanum IK, 4× PID wheel speed, encoder odometry, IMU read | `/cmd_vel` (Twist) | `/odom/unfiltered`, `/imu/data`, `/motor/rpm`, `/motor/ticks` | No `/cmd_vel` for 200 ms → wheels stop. Agent lost (ping fails) → `fullStop()` and reconnect loop. Encoder miscount → PID per wheel, CPR calibrated (700). | ✅ |
| M2 | **micro-ROS agent** (Jazzy, Docker) | Bridge ESP32 serial ↔ DDS | `/dev/lulu_base` @921600 | ROS topics of M1 | USB port swap (both CP2102 share the same serial) → udev rule by **USB port path** (`/dev/lulu_base`, `/dev/lulu_lidar`). Humble/Jazzy mismatch → whole stack pinned to Jazzy. | ✅ |
| M3 | **EKF** (`robot_localization`) | Fuse wheel odom + IMU, publish `odom→base_link` | `/odom/unfiltered`, `/imu/data` | `/odom`, TF | IMU spikes → rejection thresholds / covariances in `lulugang_ekf` config. 2D mode on. | ✅ |
| M4 | **LiDAR driver** (`sllidar_ros2`, A1) | 360° scan | `/dev/lulu_lidar` @115200 | `/scan` | `SL_RESULT_OPERATION_TIMEOUT` → wrong model/baud (fixed: `a1`, 115200). Motor stall → topic Hz drops to 0, shown red on the web RDK tab. | ✅ |
| M5 | **YOLO BPU server** (host process, Python 3.10) | Camera capture (V4L2 640×480), NV12 preprocessing, YOLO11n inference on BPU, JPEG encode | `/dev/video0` | UDP :5600 (detections JSON), :5601 (JPEG) | Camera missing → `run_robot.sh` starts without YOLO. Model load error → `/yolo/status` = `loading`. FPS drop → visible as `yolo.fps` in `/rdk/status`. | ✅ |
| M6 | **YOLO relay + range fusion** (`yolo_relay.py`, `object_range.py`) | UDP → ROS 2. Thai labels. Distance + bearing per detection. | UDP 5600/5601, `/scan`, TF `base_link→laser` | `/yolo/detections` (JSON incl. `dist`, `dist_src`, `bearing`), `/yolo/detections_msg` (vision_msgs), `/image_raw/compressed` (on demand), `/yolo/status` | Scan older than 1 s → LiDAR not used. LiDAR passes behind the object (object outside the scan plane) → class-size estimate. Box clipped at image edge → no size estimate. No TF → fallback LiDAR pose from URDF. | 🟡 (unit-tested with synthetic scan; real calibration Day 2) |
| M7 | **RDK monitor** (`rdk_monitor.py`) | On-device telemetry | `/proc`, `/sys` (thermal, BPU ratio/devfreq), topic rates | `/rdk/status` JSON 1 Hz | No data on PC → web shows "no data" (wrong `ROS_DOMAIN_ID` or bringup not running). | ✅ |
| M8 | **web_server** | HTTPS/WSS server for the phone. Audio upload, camera MJPEG relay, rosbridge proxy, URDF/mesh serving. | Phone audio/text/buttons, ROS topics | `/voice/audio`, `/voice/text`, `/voice/stop` | Certificate warning → self-signed cert auto-generated per IP. Phone disconnect → robot keeps last safe state (motions are bounded). | ✅ |
| M9 | **asr_node** | Thai speech → text | `/voice/audio` (Int16MultiArray) | `/voice/text`, `/voice/asr_status` | Cloud/network error → error status shown, operator can type instead. Bad audio level → advice in UI. Utterances saved for replay. | ✅ |
| M10 | **intent_node** (+ keyword parser, LLM agent) | Text → intent / tool calls. Dialogue memory. Greeting when a person approaches. | `/voice/text`, `/yolo/detections`, `/nav/state`, `/objects/state`, `/voice/status` | `/voice/intent`, `/voice/reply`, `/voice/reply_partial`, `/nav/cmd`, `/voice/stop` | LLM timeout / 429 rate limit → retry ×2, then error reply. Keyword path unaffected. LLM writes a fake tool call in text → parsed and executed or stripped. Moves > 3 m refused (use `go_to_place`). | ✅ (chat) / 🟡 (go_to_place on LULU) |
| M11 | **executor_node** | Execute timed motion primitives and dances | `/voice/intent`, `/voice/stop`, `/odom` | `cmd_vel_voice`, `/voice/status` | Stop → zero Twist immediately. Unknown intent → rejected with status. | ✅ |
| M12 | **behavior_node** | Follow person / find object (visual servoing + LiDAR safety) | `/voice/intent`, `/yolo/detections`, `/scan` | `cmd_vel_follow`, `/voice/status`, `/voice/reply` | Target lost → search then give up with spoken report. Obstacle < 0.35 m in front → no forward motion. | 🟡 (stretch) |
| M13 | **nav_node + Nav2 + SLAM Toolbox** | Map building, saved maps and waypoints, NavigateToPose | `/nav/cmd`, `/scan`, `/odom`, TF | `cmd_vel_auto` (via collision_monitor), `/nav/state`, `/nav/odom_in_map` | Goal unreachable → Nav2 recoveries (spin, back up, wait), then report failure. Localisation lost → re-set initial pose from web UI. Map/waypoint files stored per map in `~/maps`. | 🟡 |
| M14 | **object_memory_node** | Remember where objects were seen on the map | `/yolo/detections`, `/scan`, `/odom`, `/nav/state` | `/objects/state` | Only active in mapping/navigation mode. Stale objects age out. | 🟡 (stretch) |
| M15 | **tts_node** | Thai text → WAV | `/voice/reply` | `/voice/reply_audio`, `/voice/tts_status` | gTTS offline → MMS-TTS-tha local fallback. Phone autoplay blocked → browser speech fallback. | ✅ |
| M16 | **twist_mux** | Arbitrate velocity sources | `cmd_vel_joy` (100), `cmd_vel_key` (90), `cmd_vel_voice` (50), `cmd_vel_follow` (40), `cmd_vel_auto` (10), lock `e_stop` (255) | `/cmd_vel` | Source silent > 0.5 s → released. E-stop lock blocks all sources. | ✅ |

---

## 4. Compute allocation

### 4.1 Where each workload runs

| Workload | Engine | Device | Expected utilisation | Notes |
|---|---|---|---|---|
| YOLO11n detect, 640×640 NV12, INT8 `.bin` | **BPU** (Bayes-e) | RDK X5 | **BPU 25–45 %** at ~10 FPS | Measured 26–35 ms/frame. Throughput is capped at 15 FPS by the server. |
| Camera capture, BGR→NV12 resize, post-process (NMS), JPEG encode | CPU | RDK X5 | 1.0–1.5 cores (≈ 12–20 % of 8 cores) | `yolo_bpu_server.py` (host Python 3.10, because `hbm_runtime` is host-only) |
| Range fusion + Thai labels + ROS publish | CPU | RDK X5 | < 0.3 core | `yolo_relay.py` |
| micro-ROS agent (921600 baud serial) | CPU | RDK X5 | 0.1–0.3 core | latency-sensitive |
| EKF 50 Hz + robot_state_publisher | CPU | RDK X5 | 0.1–0.3 core | |
| sllidar driver | CPU | RDK X5 | < 0.1 core | |
| rdk_monitor | CPU | RDK X5 | < 0.05 core | 1 Hz |
| **RDK X5 total** | | | **CPU 25–45 % avg (target ≤ 60 %), BPU 25–45 %, RAM ≤ 2 GB of 8 GB, SoC ≤ 75 °C** | Idle with Docker stack: CPU ≈ 13 %, 57 °C, 0.8 GB |
| SLAM Toolbox (mapping) / AMCL + map server | CPU | Host PC | 0.5–1 core | Host offload for Stage 3 |
| Nav2 (planner, MPPI controller 20 Hz, costmaps, BT) | CPU | Host PC | 1–2 cores | MPPI is the heaviest. Planned move to RDK after Stage 3. |
| voice_control nodes (web, ASR client, intent, TTS, executor, behaviour, nav_node) | CPU | Host PC | 0.5–1 core (peaks during TTS) | |
| Thai ASR | Cloud GPU | Typhoon API | n/a | network latency dominated |
| LLM agent (function calling) | Cloud GPU | Typhoon API | n/a | free tier: 200 req/min, 8192 tokens per request |
| Wheel PID, IK, encoders, IMU | MCU | ESP32 (2 cores, 240 MHz) | < 30 % | hard real-time, independent of Linux |

### 4.2 Why this split

- **BPU** does the only dense neural workload that must run continuously on the robot (vision). This keeps the A55 cores free for real-time-ish sensor fusion.
- **The RDK X5 CPU** hosts everything that needs low latency to the sensors and the motor bridge (agent, EKF, LiDAR, range fusion). These paths must survive a Wi-Fi hiccup.
- **Host PC** runs bursty or heavy, non-safety-critical software: Nav2 MPPI, SLAM, the web/voice stack. If the PC or Wi-Fi drops, the ESP32 watchdog (200 ms) and twist_mux timeouts (0.5 s) stop the robot.
- **Cloud** provides Thai ASR/LLM quality that cannot run on-device within the time budget. The keyword parser plus offline TTS keep basic control working without the Internet.

---

## 5. ROS 2 node graph

### 5.1 Graph

```mermaid
%%{init: {'theme':'base','themeVariables':{'fontSize':'16px','fontFamily':'Arial, Helvetica, sans-serif','primaryColor':'#E3F2FD','primaryTextColor':'#1F2A44','primaryBorderColor':'#1565C0','lineColor':'#7A869A','textColor':'#1F2A44','titleColor':'#1F2A44','edgeLabelBackground':'#FFFFFF','clusterBkg':'#F5F7FA','clusterBorder':'#7A869A'}}}%%
flowchart LR
  subgraph ESP["ESP32 (micro-ROS)"]
    FWN["lulu_robot_base_node"]
  end
  subgraph RDK["RDK X5 — Docker lulugang:jazzy"]
    AG["micro_ros_agent"]
    EKFN["ekf_filter_node"]
    RSP["robot_state_publisher"]
    SLL["sllidar_node"]
    REL["yolo_bpu_relay"]
    MON["rdk_monitor"]
  end
  YS["yolo_bpu_server<br/>(host process, non-ROS)"]
  subgraph PC["Host PC — ROS 2 Jazzy"]
    WEB["web_server"]
    ASRN["asr_node"]
    INT["intent_node"]
    TTSN["tts_node"]
    EXE["executor_node"]
    BEHN["behavior_node"]
    NAVN["nav_node"]
    N2["Nav2 + slam_toolbox"]
    OBJ["object_memory_node"]
    MUXN["twist_mux"]
    RB["rosbridge_websocket"]
  end

  FWN <-->|"serial XRCE-DDS"| AG
  AG -->|"/odom/unfiltered, /imu/data"| EKFN
  EKFN -->|"/odom, TF"| N2
  SLL -->|"/scan"| REL
  SLL -->|"/scan"| N2
  YS -->|"UDP 5600/5601"| REL
  REL -->|"/yolo/detections"| INT
  REL -->|"/yolo/detections"| BEHN
  REL -->|"/yolo/detections"| OBJ
  REL -->|"/image_raw/compressed"| WEB
  MON -->|"/rdk/status"| WEB
  WEB -->|"/voice/audio"| ASRN
  ASRN -->|"/voice/text"| INT
  WEB -->|"/voice/text, /voice/stop"| INT
  INT -->|"/voice/intent"| EXE
  INT -->|"/voice/intent"| BEHN
  INT -->|"/voice/reply"| TTSN
  TTSN -->|"/voice/reply_audio"| WEB
  INT -->|"/nav/cmd"| NAVN
  NAVN -->|"NavigateToPose action"| N2
  NAVN -->|"/nav/state"| INT
  OBJ -->|"/objects/state"| INT
  EXE -->|"cmd_vel_voice"| MUXN
  BEHN -->|"cmd_vel_follow"| MUXN
  N2 -->|"cmd_vel_auto"| MUXN
  MUXN -->|"/cmd_vel"| AG
  RSP -->|"/robot_description, /tf_static"| RB
  RB <-->|"WSS /rosbridge"| WEB

  classDef sen fill:#BBDEFB,stroke:#1565C0,stroke-width:2px,color:#1F2A44
  classDef ai  fill:#E1BEE7,stroke:#6A1B9A,stroke-width:2px,color:#1F2A44
  classDef pln fill:#FFE0B2,stroke:#E65100,stroke-width:2px,color:#1F2A44
  classDef act fill:#C8E6C9,stroke:#2E7D32,stroke-width:2px,color:#1F2A44
  classDef pwr fill:#FFF59D,stroke:#F9A825,stroke-width:2px,color:#1F2A44
  classDef ext fill:#B2EBF2,stroke:#00838F,stroke-width:2px,color:#1F2A44
  class FWN act
  class AG,EKFN,RSP,SLL,REL,MON ai
  class YS sen
  class WEB,ASRN,INT,TTSN,EXE,BEHN,NAVN,N2,OBJ,MUXN,RB pln
  style ESP fill:#E8F5E9,stroke:#2E7D32,color:#1B5E20,stroke-width:2px
  style RDK fill:#F3E5F5,stroke:#6A1B9A,color:#4A148C,stroke-width:2px
  style PC fill:#FFF3E0,stroke:#E65100,color:#BF360C,stroke-width:2px
  linkStyle default stroke:#7A869A,stroke-width:2px
```

PNG export: [images/ros2_node_graph.png](images/ros2_node_graph.png)

### 5.2 Interfaces (topics / services / actions)

| Interface | Kind | Type | Publisher → Subscriber(s) | Rate |
|---|---|---|---|---|
| `/cmd_vel` | topic | `geometry_msgs/Twist` | twist_mux → ESP32 (via agent) | 0–20 Hz (event) |
| `cmd_vel_voice` / `cmd_vel_follow` / `cmd_vel_auto` / `cmd_vel_key` / `cmd_vel_joy` | topic | `geometry_msgs/Twist` | executor / behavior / Nav2 collision_monitor / teleop → twist_mux | 10–20 Hz while active |
| `e_stop` | topic | `std_msgs/Bool` | operator → twist_mux (lock) | event |
| `/odom/unfiltered` | topic | `nav_msgs/Odometry` | ESP32 → EKF | ~38–40 Hz |
| `/imu/data` | topic | `sensor_msgs/Imu` | ESP32 → EKF | ~38–40 Hz |
| `/motor/rpm`, `/motor/ticks` | topic | firmware debug arrays | ESP32 → (debug) | ~38–40 Hz |
| `/odom` + TF `odom→base_link` | topic | `nav_msgs/Odometry`, `tf2_msgs/TFMessage` | EKF → Nav2, object_memory, web | 50 Hz configured (~40 Hz measured) |
| `/robot_description`, `/tf_static` | topic (latched) | `std_msgs/String`, `tf2_msgs/TFMessage` | robot_state_publisher → all | on start |
| `/scan` | topic | `sensor_msgs/LaserScan` | sllidar_node → Nav2, SLAM, relay, behavior, object_memory, web | ~10 Hz |
| `/yolo/detections` | topic | `std_msgs/String` (JSON: `cls,name,th,conf,box,dist,dist_src,bearing`) | yolo_bpu_relay → intent, behavior, object_memory, web | ~10 Hz |
| `/yolo/detections_msg` | topic | `vision_msgs/Detection2DArray` | yolo_bpu_relay → (standard consumers) | ~10 Hz when subscribed |
| `/yolo/status` | topic | `std_msgs/String` JSON | relay → web | 0.5 Hz |
| `/image_raw/compressed` | topic | `sensor_msgs/CompressedImage` (JPEG) | relay → web_server | ≤ 10 Hz, **only while a viewer is subscribed** |
| `/rdk/status` | topic | `std_msgs/String` JSON (CPU per core, RAM, temps, BPU load/MHz, YOLO fps/ms/objects, topic Hz) | rdk_monitor → web | 1 Hz |
| `/voice/audio` | topic | `std_msgs/Int16MultiArray` (16 kHz mono) | web_server → asr_node | per utterance |
| `/voice/text` | topic | `std_msgs/String` | asr_node / web (typed) → intent_node | per utterance |
| `/voice/intent` | topic | `std_msgs/String` JSON | intent_node → executor, behavior | per command |
| `/voice/reply`, `/voice/reply_partial` | topic | `std_msgs/String` | intent / behavior → tts, web | per reply / streaming |
| `/voice/reply_audio` | topic | `std_msgs/UInt8MultiArray` (WAV) | tts_node → web_server | per reply |
| `/voice/stop` | topic | `std_msgs/Empty` | web / intent → executor, behavior, nav_node | event |
| `/voice/status`, `/voice/asr_status`, `/voice/tts_status` | topic | `std_msgs/String` JSON | executor/behavior, asr, tts → web, intent | event |
| `/nav/cmd` | topic | `std_msgs/String` JSON (`mode`, `goto`, `goal`, `save_waypoint`, `cancel`, …) | intent / web → nav_node | event |
| `/nav/state` | topic (transient local) | `std_msgs/String` JSON | nav_node → intent, web, object_memory | on change |
| `/nav/odom_in_map` | topic | `geometry_msgs/PoseStamped` | nav_node → web | 10 Hz |
| `/objects/state` | topic (transient local) | `std_msgs/String` JSON | object_memory → intent, web | on change |
| `/initialpose` | topic | `geometry_msgs/PoseWithCovarianceStamped` | nav_node → AMCL | event |
| `navigate_to_pose` | **action** | `nav2_msgs/action/NavigateToPose` | nav_node (client) → Nav2 bt_navigator | per goal |
| slam_toolbox / map_saver services | **service** | `slam_toolbox/srv/*`, `nav2_msgs/srv/SaveMap` | nav_node → slam_toolbox / map_saver | event |
| `/rosapi/*` | **service** | `rosapi_msgs/srv/*` | web (via rosbridge) → rosapi | on page load |

---

## 6. Module → process/thread → CPU core → real-time constraint

RDK X5 cores are numbered 0–7. Today all processes use the default Linux scheduler (no pinning). The affinity column is the **planned pinning**, to be applied with `taskset -c` / `docker run --cpuset-cpus` on Day 7 **if** the `/rdk/status` per-core view shows contention during rehearsal (trigger: any core > 90 % for > 5 s, or YOLO FPS < 9).

| Module | Process (thread model) | Machine | Planned core affinity | Real-time constraint | Priority / policy |
|---|---|---|---|---|---|
| Wheel PID + IK + encoders + IMU | ESP32 FreeRTOS loop + 20 ms rclc timer | ESP32 | ESP32 core 1 (Arduino loop) | **Hard**: 20 ms period, cmd watchdog 200 ms | n/a (MCU) |
| micro-ROS agent | `micro_ros_agent` (C++, serial reader + DDS threads) | RDK X5 | core 1 | **Firm**: serial must be drained at 921600 baud. Jitter < 10 ms. | `SCHED_OTHER`, nice −5 (planned) |
| EKF | `ekf_node` (C++, single-threaded executor, 50 Hz timer) | RDK X5 | core 2 | **Firm**: 20 ms period, TF age < 50 ms for Nav2 | default |
| robot_state_publisher | C++ single executor | RDK X5 | core 2 | Soft (static TF) | default |
| sllidar_node | C++ (driver thread + publish) | RDK X5 | core 3 | **Firm**: scan every ~100 ms, no lost scans | default |
| YOLO BPU server | Python 3.10 process: capture loop, BPU inference call (blocking), UDP send | RDK X5 host | cores 4–5 | **Soft**: ≥ 9 FPS, ≤ 40 ms inference | default |
| yolo_bpu_relay + range fusion | rclpy single-threaded executor (5 ms UDP poll timer + scan callback) | RDK X5 (Docker) | core 6 | Soft: detection-to-topic < 20 ms. Scan age < 1 s. | default |
| rdk_monitor | rclpy, 1 Hz timer | RDK X5 (Docker) | core 6 | Best effort | nice +10 |
| (reserve) | — | RDK X5 | cores 0, 7 | OS, sshd, Docker, USB IRQs / future Nav2-on-RDK | — |
| Nav2 (bt_navigator, controller_server MPPI 20 Hz, planner_server, costmaps, collision_monitor) | separate C++ processes (multi-threaded) | Host PC | unpinned | **Firm**: controller 50 ms period. Costmap update ≥ 5 Hz. | default |
| SLAM Toolbox / AMCL / map_server | C++ processes | Host PC | unpinned | Soft: map update 5 s, scan processing < 100 ms | default |
| web_server | Python aiohttp asyncio loop + rclpy spin thread | Host PC | unpinned | Soft: WS message < 100 ms | default |
| asr_node | rclpy + HTTP client (cloud) | Host PC | unpinned | Soft: ≤ 1.5 s per utterance (target) | default |
| intent_node | rclpy multi-threaded executor + LLM HTTP streaming thread | Host PC | unpinned | Soft: keyword path < 50 ms. LLM first token < 1.5 s. | default |
| tts_node | rclpy + gTTS HTTP / MMS local model | Host PC | unpinned | Soft: < 1.5 s per sentence | default |
| executor_node / behavior_node | rclpy, 20 Hz control timers | Host PC | unpinned | **Firm**: publish Twist at 10–20 Hz while moving (twist_mux timeout 0.5 s) | default |
| twist_mux | C++ | Host PC | unpinned | **Firm**: forward < 5 ms, timeout 0.5 s | default |

---

## 7. Safety chain (defence in depth)

1. **STOP button / "หยุด"** → `/voice/stop` → executor, behavior and nav_node cancel immediately. Zero Twist is published.
2. **twist_mux**: every source times out after 0.5 s. `e_stop` lock (priority 255) blocks all sources.
3. **Nav2 collision_monitor** sits between the controller and twist_mux (`cmd_vel_auto`). Costmap inflation radius is 0.70 m and robot radius 0.22 m.
4. **behavior_node** LiDAR guard: no forward motion if an obstacle is < 0.35 m in front.
5. **ESP32 watchdog**: no `/cmd_vel` for 200 ms → motors stop. Agent link lost → `fullStop()`.
6. **Speed cap** in firmware: 0.8 × 60 RPM ≈ 0.25 m/s.

---

## Change log

| Version | Date | Change |
|---|---|---|
| 1.0 | 2026-12-01 | First version |
| 1.1 | 2026-12-02 | High-contrast diagram colours (light fills, dark text, grey arrows), PNG exports in `docs/images/` |
