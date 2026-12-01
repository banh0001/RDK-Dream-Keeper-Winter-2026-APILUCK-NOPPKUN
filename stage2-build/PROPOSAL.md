# Service Robot Kit for Autonomous Navigation on RDK X5 — Stage 2 Proposal

| Field | Value |
|---|---|
| Document | `PROPOSAL.md` (entry document) |
| Version | 1.1 |
| Date | 2026-12-02 |
| Challenge | D-Robotics **Robotics Dream Keeper Challenge** — Stage 2: Build Challenge ("Design Your Own Intelligent Robot") |
| Participant | Apiluck Noppkun (Bruce) — GitHub `banh0001` |
| Repository | https://github.com/banh0001/RDK-Dream-Keeper-Winter-2026-APILUCK-NOPPKUN |
| Hardware baseline | D-Robotics **RDK X5** |
| Stage 3 demo | **2026-12-10** |

**Contents**

1. [Challenge 1 — Concept & Application Design](#challenge-1--concept--application-design) → full detail: [docs/CONCEPT.md](docs/CONCEPT.md)
2. [Challenge 2 — AI System Architecture](#challenge-2--ai-system-architecture) → full detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
3. [Challenge 3 — Engineering Plan](#challenge-3--engineering-plan)
   - BOM → [docs/BOM.md](docs/BOM.md)
   - Roadmap → [ROADMAP.md](ROADMAP.md)
   - Risks → [docs/RISKS.md](docs/RISKS.md)
   - Project structure → [docs/PROJECT_STRUCTURE.md](docs/PROJECT_STRUCTURE.md)
4. [Requirements traceability](#requirements-traceability) — Stage 2 spec → where each item is answered
5. [Showcase file](#showcase-file) → [projects/ApiluckNoppkun-Project-ServiceRobotNav.md](projects/ApiluckNoppkun-Project-ServiceRobotNav.md)

---

## Summary

Voice assistants are now common, but most of them understand Thai poorly, and none can physically move around a home. Home robots, meanwhile, are usually controlled through apps or joysticks. That is hard for people who aren't comfortable with technology, such as older family members, and inconvenient when your hands are busy. We wanted a robot that anyone at home could use just by talking to it in everyday Thai, without installing anything new or learning special commands. That is why we built LULU (ลูลู่).

LULU is an indoor 4-wheel mecanum robot built on the RDK X5. It uses your own smartphone as its microphone, speaker and dashboard. You can tell it to drive ("เดินหน้าหนึ่งเมตร"), to go to a named room ("ไปห้องครัว") using Nav2, or ask what it sees ("เห็นอะไรบ้าง"). LULU runs YOLO11n on the RDK X5 BPU (~9.6 FPS) and fuses each detection with RPLidar A1 data. This lets it tell you what is in front of it and how far away each thing is.

An ESP32 with micro-ROS handles mecanum kinematics and 4× PID motor control at 50 Hz. The RDK X5 runs EKF sensor fusion, the LiDAR driver and the vision bridge. A host PC runs Nav2, SLAM Toolbox and the voice/web stack. Thai speech recognition and the LLM agent run on the Typhoon API. If the internet goes down, an offline keyword parser takes over so the basic commands keep working.

---

## Challenge 1 — Concept & Application Design

> Full version: [docs/CONCEPT.md](docs/CONCEPT.md)

| Item | Design brief |
|---|---|
| **Scenario** | Indoor lab / classroom / home-like rooms. Flat floor, ~5 × 8 m mapped area with 2–4 named places. Normal indoor lighting. People walking around. Robot speed ≤ 0.25 m/s. Wi-Fi between robot, PC and phone. Internet for cloud speech (an offline fallback exists). |
| **User** | Thai-speaking non-technical people (visitors, elderly, students) who speak to the robot through their own phone browser. Push-to-talk; the robot answers by voice and text. An operator uses the same web UI to build maps, save places and monitor the RDK X5. |
| **Core AI capabilities** | **Perception:** YOLO11n on BPU (80 classes, Thai labels) + camera–LiDAR range fusion. 2D SLAM / AMCL. EKF odometry. **Decision:** Thai ASR → keyword parser (instant, offline) or LLM agent with robot tools (`go_to_place`, `look_around`, `move_robot`, `express`, `stop_robot`, …), plus dialogue state and auto-greeting. **Actuation:** Nav2 (NavFn + MPPI) and motion primitives → twist_mux → ESP32 mecanum IK + PID. Thai TTS. |
| **Innovation** | Thai-first voice interface with no app. Answers are **grounded in metres** (BPU vision fused with LiDAR; the LLM may only answer from sensor tools). Hybrid keyword/LLM understanding for speed and robustness. Safe multi-source arbitration with e-stop. Live on-device compute telemetry (CPU/BPU/temperature/FPS) on the phone. |

### Measurable goals

| # | Goal | Target |
|---|---|---|
| G1 | YOLO11n throughput on BPU | ≥ 9 FPS  |
| G2 | Inference latency | ≤ 40 ms/frame  |
| G3 | Distance error, LiDAR-fused, 0.5–3 m | ≤ 10 cm mean |
| G4 | Person detection recall, 0.5–4 m | ≥ 90 % |
| G5 | Voice → motion latency, keyword path | ≤ 2.5 s p90 |
| G6 | Voice → motion latency, LLM path | ≤ 4.0 s p90 |
| G7 | Thai command recognition, 20-command test set | ≥ 80 % |
| G8 | Voice navigation to a saved place | ≥ 80 % success within 0.25 m / 0.25 rad |
| G9 | Stop latency | ≤ 0.5 s (button), ≤ 2.5 s (spoken) |
| G10 | Sensor rates during demo | `/odom` ≥ 30 Hz, `/scan` ≥ 5 Hz, no gap > 1 s |
| G11 | RDK X5 budget | CPU ≤ 60 % avg, SoC ≤ 75 °C |
| G12 | Battery run | ≥ 30 min without reboot |

---

## Challenge 2 — AI System Architecture

> Full version with module failure modes, the complete interface table and the core-affinity table: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

### System flow

```mermaid
%%{init: {'theme':'base','themeVariables':{'fontSize':'16px','fontFamily':'Arial, Helvetica, sans-serif','primaryColor':'#E3F2FD','primaryTextColor':'#1F2A44','primaryBorderColor':'#1565C0','lineColor':'#7A869A','textColor':'#1F2A44','titleColor':'#1F2A44','edgeLabelBackground':'#FFFFFF','clusterBkg':'#F5F7FA','clusterBorder':'#7A869A'}}}%%
flowchart LR
  subgraph S["Sensors"]
    MIC["Phone mic"]
    RGB["Astra Pro RGB"]
    LIDAR["RPLidar A1"]
    ODO["Encoders + MPU6050"]
  end
  subgraph AI["AI / Perception"]
    ASR["Thai ASR (cloud)"]
    NLU["Keyword parser / LLM agent"]
    YOLO["YOLO11n on BPU"]
    FUSE["Camera + LiDAR range"]
    LOC["EKF + SLAM / AMCL"]
  end
  subgraph P["Planning / State"]
    INT["intent_node"]
    NAV["Nav2"]
    MOT["Motion primitives"]
    MUX["twist_mux + e-stop"]
  end
  subgraph A["Actuators"]
    ESP["ESP32 IK + PID"]
    WHL["4x mecanum wheels"]
    SPK["Thai TTS on phone"]
  end
  MIC --> ASR --> NLU --> INT
  RGB --> YOLO --> FUSE --> INT
  LIDAR --> FUSE
  LIDAR --> LOC
  ODO --> LOC --> NAV
  INT --> NAV --> MUX
  INT --> MOT --> MUX
  MUX --> ESP --> WHL
  INT --> SPK

  classDef sen fill:#BBDEFB,stroke:#1565C0,stroke-width:2px,color:#1F2A44
  classDef ai  fill:#E1BEE7,stroke:#6A1B9A,stroke-width:2px,color:#1F2A44
  classDef pln fill:#FFE0B2,stroke:#E65100,stroke-width:2px,color:#1F2A44
  classDef act fill:#C8E6C9,stroke:#2E7D32,stroke-width:2px,color:#1F2A44
  classDef pwr fill:#FFF59D,stroke:#F9A825,stroke-width:2px,color:#1F2A44
  classDef ext fill:#B2EBF2,stroke:#00838F,stroke-width:2px,color:#1F2A44
  class MIC,RGB,LIDAR,ODO sen
  class ASR,NLU,YOLO,FUSE,LOC ai
  class INT,NAV,MOT,MUX pln
  class ESP,WHL,SPK act
  style S fill:#E3F2FD,stroke:#1565C0,color:#0D47A1,stroke-width:2px
  style AI fill:#F3E5F5,stroke:#6A1B9A,color:#4A148C,stroke-width:2px
  style P fill:#FFF3E0,stroke:#E65100,color:#BF360C,stroke-width:2px
  style A fill:#E8F5E9,stroke:#2E7D32,color:#1B5E20,stroke-width:2px
  linkStyle default stroke:#7A869A,stroke-width:2px
```

PNG export: [docs/images/system_flow.png](docs/images/system_flow.png). More diagrams (hardware topology, detailed flow, ROS 2 graph) are in [ARCHITECTURE.md](docs/ARCHITECTURE.md).

### Module overview

| Module | Responsibility | Main I/O | Key failure mode → handling |
|---|---|---|---|
| ESP32 firmware | IK, 4× PID 50 Hz, odometry, IMU | `/cmd_vel` → `/odom/unfiltered`, `/imu/data` | No command for 200 ms or agent lost → motors stop |
| micro-ROS agent + EKF + LiDAR | Robot I/O and fused odometry on the RDK X5 | serial/USB → `/odom`, `/scan`, TF | Device swap → udev by port path |
| YOLO BPU server + relay | Detection on BPU, Thai labels, distance | camera → `/yolo/detections` | Stale scan → size-based estimate. Camera missing → run without YOLO. |
| rdk_monitor | Board telemetry | `/proc`, `/sys` → `/rdk/status` | No data → web shows a warning |
| web_server / asr / intent / tts | Phone UI, speech, understanding, replies | audio → intents, replies | Cloud down → keyword path + typed input + offline TTS |
| executor / behavior | Motion primitives, follow/find | intents → `cmd_vel_voice/follow` | Stop overrides; LiDAR guard 0.35 m |
| nav_node + Nav2 + SLAM | Maps, waypoints, NavigateToPose | `/nav/cmd` → `cmd_vel_auto` | Recoveries, then a spoken failure report |
| twist_mux | Arbitrate velocity sources | `cmd_vel_*` → `/cmd_vel` | 0.5 s timeouts; e-stop lock |

### Compute allocation

| Unit | Runs | Expected utilisation |
|---|---|---|
| **RDK X5 BPU** | YOLO11n 640×640 INT8 (NV12) | **25–45 %** at ~10 FPS |
| **RDK X5 CPU** (8× A55) | camera capture + pre/post-processing, JPEG, range fusion, micro-ROS agent, EKF 50 Hz, LiDAR driver, telemetry | **25–45 % avg** (limit 60 %). Measured idle with stack: ~13 %, 57 °C. |
| **Host PC CPU** | Nav2 (MPPI 20 Hz), SLAM Toolbox / AMCL, voice_control web/ASR client/intent/TTS | 2–4 cores peak |
| **Cloud** | Thai ASR, LLM (Typhoon) | n/a (network latency bound) |
| **ESP32** | PID, IK, encoders, IMU | < 30 %, hard real-time 20 ms |

### ROS 2 node graph (summary)

| Node | Machine | Publishes (type, rate) | Subscribes |
|---|---|---|---|
| `lulu_robot_base_node` (ESP32) | ESP32 | `/odom/unfiltered` (Odometry, ~40 Hz), `/imu/data` (Imu, ~40 Hz) | `/cmd_vel` (Twist) |
| `ekf_filter_node` | RDK X5 | `/odom` (Odometry, 50 Hz cfg), TF | `/odom/unfiltered`, `/imu/data` |
| `sllidar_node` | RDK X5 | `/scan` (LaserScan, ~10 Hz) | — |
| `yolo_bpu_relay` | RDK X5 | `/yolo/detections` (String JSON, ~10 Hz), `/yolo/detections_msg` (Detection2DArray), `/image_raw/compressed` (on demand) | `/scan`, TF |
| `rdk_monitor` | RDK X5 | `/rdk/status` (String JSON, 1 Hz) | `/scan`, `/odom`, `/imu/data`, `/yolo/*` |
| `web_server` | PC | `/voice/audio` (Int16MultiArray), `/voice/text`, `/voice/stop` | `/voice/*`, `/yolo/*`, `/rdk/status`, camera |
| `asr_node` | PC | `/voice/text` | `/voice/audio` |
| `intent_node` | PC | `/voice/intent`, `/voice/reply`, `/nav/cmd` | `/voice/text`, `/yolo/detections`, `/nav/state` |
| `nav_node` | PC | `/nav/state`, `/initialpose`; **action client** `navigate_to_pose` | `/nav/cmd` |
| `executor_node` / `behavior_node` | PC | `cmd_vel_voice` / `cmd_vel_follow` (Twist, 10–20 Hz) | `/voice/intent`, `/voice/stop` |
| `twist_mux` | PC | `/cmd_vel` | `cmd_vel_*`, `e_stop` |

The thread/process → core-affinity → real-time table is in [ARCHITECTURE.md §6](docs/ARCHITECTURE.md#6-module--processthread--cpu-core--real-time-constraint).

---

## Challenge 3 — Engineering Plan

### BOM (summary)

> Full table with interfaces, voltages, supplier column and power budget: [docs/BOM.md](docs/BOM.md)

| Part | Model | Qty | Price (THB) |
|---|---|---|---|
| Main computer | D-Robotics RDK X5 | 1 | Free |
| LiDAR | RPLidar A1 | 1 | Free |
| Depth camera | Orbbec Astra Pro | 1 | Free |
| Motor driver | Cytron MD10C (10 A, 5–30 V) | 4 | 1790 |
| Gear motor + encoder | Sha Yang Ye IG32E-100K (12 V, 60 RPM) — Cytron TH | 4 | 6800 |
| Microcontroller | ESP32 | 1 | 150 |
| IMU | MPU6050 | 1 | 100 |
| Battery | Li-ion 12 V | 2 | 800 |
| Power regulation | Buck 12 V → 5 V / 5 A | 1 | 50 |
| Wheels | Mecanum 100 mm | 4 | Free |
| E-stop | - | 4 | 100 |
| **Total (estimated)** | | | **9,790** |

### Roadmap (summary)

> Full daily plan, exit checks and timeline diagram: [ROADMAP.md](ROADMAP.md)

| Week | Date | Milestone |
|---|---|---|
| W1 | 12-01 | ✅ Telemetry tab, camera–LiDAR distance, Stage 2 docs |
| W1 | 12-02 | Full system run, distance calibration, power test |
| W1 | 12-03 | Map demo area, save waypoints |
| W1 | 12-04 | Nav2 tuning, 10-run test (network pivot check) |
| W1 | 12-05 | Voice → go_to_place end-to-end, latency tests (perception pivot check) |
| W1 | 12-06 | Perception in demo, nav pivot check |
| W1 | 12-07 | **Feature freeze**, 3 rehearsals, 30-min battery run |
| W2 | 12-08 | Record footage, benchmarks |
| W2 | 12-09 | Edit video, publish repo, community post, PR |
| W2 | **12-10** | **Stage 3 demo** |

### Top 5 risks (summary)

> Full mitigation and fallback plans: [docs/RISKS.md](docs/RISKS.md)

| ID | Risk | Pivot trigger | Fallback |
|---|---|---|---|
| R1 | Navigation unreliable on the real robot | < 6/10 successes by 12-06 | 2 short waypoints, then voice motion primitives |
| R2 | Network / DDS between RDK, PC, phone | PC topic rate < 50 % of RDK rate by 12-04 | Ethernet tether, or move Nav2 controller to RDK |
| R3 | Cloud ASR/LLM unavailable at venue | ASR median > 2 s or outage > 1 min by 12-08 | Keyword-only demo script + typed input |
| R4 | Perception accuracy (no depth, uncalibrated) | Distance error > 20 cm or recall < 80 % by 12-05 | Coarse range bands (near / ~1 m / far) |
| R5 | Hardware / power (brown-out, USB swap) | Any reboot/disconnect in a 30-min rehearsal by 12-07 | Separate power for RDK X5 + powered USB hub |

### Project structure (summary)

> Full tree and conventions: [docs/PROJECT_STRUCTURE.md](docs/PROJECT_STRUCTURE.md)

> In the repository these Stage 2 documents live in the `stage2-build/` folder, next to `stage1-ignite/`. The tree below is the planned layout of the robot code.

```text
lulugang-mecanum/
├── PROPOSAL.md  ROADMAP.md  README.md
├── docs/        # CONCEPT, ARCHITECTURE, BOM, RISKS, PROJECT_STRUCTURE, images/
├── firmware/    # ESP32 PlatformIO + micro-ROS (Jazzy)
├── src/         # ROS 2 packages: lulugang_*, sllidar_ros2, voice_control
├── rdk/         # Docker image, run_robot.sh, udev rules, yolo_bpu/
├── models/      # BPU model notes (binaries not committed)
├── launch/      # top-level demo launch files
├── scripts/     # pre-flight / benchmark helpers
└── projects/    # challenge showcase file
```

## Requirements traceability

How each Stage 2 requirement maps to this repository.

| Stage 2 requirement | Where it is answered |
|---|---|
| C1 Scenario · User · Core AI · Innovation | [Challenge 1](#challenge-1--concept--application-design), [CONCEPT.md §2–5](docs/CONCEPT.md) |
| C1 Measurable goals (FPS, latency, success) | [Measurable goals G1–G12](#measurable-goals), [CONCEPT.md §6](docs/CONCEPT.md#6-measurable-goals-acceptance-criteria-for-stage-3) |
| C2 System flow diagram | [System flow](#system-flow), [ARCHITECTURE.md §1–2](docs/ARCHITECTURE.md) (Mermaid + PNG in `docs/images/`) |
| C2 Module design (I/O, failure modes) | [Module overview](#module-overview), [ARCHITECTURE.md §3](docs/ARCHITECTURE.md#3-module-design) |
| C2 Compute allocation (BPU / CPU / host) | [Compute allocation](#compute-allocation), [ARCHITECTURE.md §4](docs/ARCHITECTURE.md#4-compute-allocation) |
| C2 ROS 2 node graph (topics, actions, types, rates) | [Node graph](#ros-2-node-graph-summary), [ARCHITECTURE.md §5](docs/ARCHITECTURE.md#5-ros-2-node-graph) |
| C2 Module → process/thread → core → real-time table | [ARCHITECTURE.md §6](docs/ARCHITECTURE.md#6-module--processthread--cpu-core--real-time-constraint) |
| C3 BOM (part, qty, supplier/SKU, notes) | [BOM summary](#bom-summary), [docs/BOM.md](docs/BOM.md) |
| C3 Timeline through Stage 3 demo | [Roadmap summary](#roadmap-summary), [ROADMAP.md](ROADMAP.md) |
| C3 Top 5 risks + mitigation + pivot trigger | [Top 5 risks](#top-5-risks-summary), [docs/RISKS.md](docs/RISKS.md) |
| C3 GitHub structure + conventions | [Project structure](#project-structure-summary), [docs/PROJECT_STRUCTURE.md](docs/PROJECT_STRUCTURE.md) |
| Header with version + date | Every document starts with a Version / Date table |
| Diagrams legible, high contrast, English | All Mermaid diagrams use light fills with dark text; PNG copies on white in `docs/images/` |
| Community share | Post link in [projects/ApiluckNoppkun-Project-ServiceRobotNav.md](projects/ApiluckNoppkun-Project-ServiceRobotNav.md) |

### Core skills (competency checklist)

| Competency | Evidence |
|---|---|
| Requirements → architecture traceability | Goals G1–G12 → modules M1–M16 → day-by-day exit checks in ROADMAP.md → pivot triggers in RISKS.md |
| ROS 2 graph and message design | Namespaced topics (`/voice/*`, `/nav/*`, `/yolo/*`, `/rdk/*`), standard messages first, one `/cmd_vel` writer (twist_mux), interface table with types and rates |
| On-device resource budgeting (BPU vs CPU) | YOLO11n on BPU (measured 9.6 FPS, 26–35 ms), CPU budget ≤ 60 %, per-core plan, live `/rdk/status` telemetry |
| Risk-driven iteration and test planning | 5 scored risks with dated pivot triggers, each tied to a measured goal and a roadmap checkpoint |

---

## Showcase file

The challenge PR file is [projects/ApiluckNoppkun-Project-ServiceRobotNav.md](projects/ApiluckNoppkun-Project-ServiceRobotNav.md) (pattern `<ParticipantName>-Project-<ProjectSlug>.md`). The video and community-post links are added on 12-09.

## Change log

| Version | Date | Change |
|---|---|---|
| 1.0 | 2026-12-01 | First complete Stage 2 proposal |
| 1.1 | 2026-12-02 | High-contrast diagram colours + PNG exports, BOM prices and total, week column in roadmap, requirements traceability and competency tables, showcase file renamed |
