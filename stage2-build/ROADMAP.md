# LULUGANG MECANUM — Roadmap to the Stage 3 Demo

| Field | Value |
|---|---|
| Document | `ROADMAP.md` |
| Version | 1.1 |
| Date | 2026-12-02 |
| Demo day | **Thursday 2026-12-10** |
| Team / capacity | 1 developer × ~5 h/day → **~45 h** from 12-01 to 12-09 (+ demo day) |

Plan unit: **one day** (the time to the demo is short), grouped into **Week 1 (12-01 → 12-07)** and **Week 2 (12-08 → 12-10)**. Each day ends with a **check**: a measurable exit criterion linked to the goals G1–G12 in [docs/CONCEPT.md](docs/CONCEPT.md#6-measurable-goals-acceptance-criteria-for-stage-3). Pivot dates come from [docs/RISKS.md](docs/RISKS.md).

---

## 0. Already done (before 2026-12-01)

| Area | Result | Evidence |
|---|---|---|
| Firmware | ESP32 micro-ROS firmware (mecanum IK, 4× PID at 50 Hz, encoders, MPU6050). Built for **ROS 2 Jazzy**. One-command build/upload script. | `/odom/unfiltered`, `/imu/data` ~38–40 Hz |
| RDK X5 bring-up | Jazzy stack in Docker (`lulugang:jazzy`): micro-ROS agent, EKF, robot_state_publisher, RPLidar A1. One script `run_robot.sh`. Stable device names via udev (by USB port). | `/odom` ~40 Hz, `/scan` ~10 Hz on the PC |
| BPU vision | YOLO11n on the RDK X5 BPU from the Astra Pro RGB stream, bridged to ROS 2 with Thai labels | **9.6 FPS, 26–35 ms/frame** |
| Voice control (PC) | Thai push-to-talk from a phone browser → Typhoon ASR → keyword parser / LLM agent with tools → motion, dances, gestures. Thai TTS replies on the phone. | Web UI on `https://<pc>:8443` |
| Conversation | Robot persona "ลูลู่" (LULU). Answers "what do you see?" from the real camera. Greets people who walk up. Gestures (hello, happy, yes, no, sad). | 169 unit tests passing |
| Web UI | 3D digital twin from the real URDF, camera + YOLO overlay, LiDAR view, map/navigation tab, **RDK X5 live telemetry tab** (CPU per core, BPU, temperature, RAM, YOLO FPS, sensor Hz). | |
| Distance | Camera + LiDAR fusion gives metres to every detection, with a class-size fallback. Shown on the web and spoken. | Synthetic-scan test: 2.00 m |
| Navigation software | `nav_node`: SLAM Toolbox mapping, saved maps, named waypoints, Nav2 NavigateToPose. Voice tool `go_to_place`. | Tested on an earlier mecanum base / simulation. **Not yet on LULU.** |
| Docs | Stage 2 proposal (this repo), setup guides | — |

---

## Feature priority and cut list

| Priority | Feature | Status | Rule |
|---|---|---|---|
| **P0 — MVP** | Thai voice motion commands + **stop** (keyword path) | ✅ | Must work offline |
| **P0 — MVP** | YOLO on BPU: person/object detection **with distance**, shown on the phone | 🟡 calibrate | Must reach G1–G3 |
| **P0 — MVP** | Voice navigation: "ไปห้องครัว" ("go to the kitchen") → Nav2 to a saved waypoint | 🟡 field test | Must reach G8 or pivot (R1) |
| **P0 — MVP** | Web UI live: twist, camera, map, RDK X5 telemetry | ✅ | — |
| P1 | LLM conversation: greeting, "what do you see / how far", persona | ✅ | Cut first if cloud is unreliable (R3) |
| P1 | Auto-greet when a person approaches | ✅ | Disable if it misfires in the demo area |
| P2 | Follow-me, find an object, object memory on map | 🟡 | Only if P0 is done by 12-07 |
| P3 — cut | Astra depth (Orbbec SDK), Nav2 on the RDK X5, offline Thai ASR, CPU pinning | ⬜ | After Stage 3 |

**Feature freeze: 2026-12-07 (end of day).** After that, only bug fixes, rehearsal and media work.

---

## Daily plan

```mermaid
%%{init: {'theme':'base','themeVariables':{'fontSize':'15px','fontFamily':'Arial, Helvetica, sans-serif','primaryColor':'#E3F2FD','primaryTextColor':'#1F2A44','primaryBorderColor':'#1565C0','lineColor':'#7A869A','textColor':'#1F2A44','titleColor':'#1F2A44','edgeLabelBackground':'#FFFFFF','clusterBkg':'#F5F7FA','clusterBorder':'#7A869A'}}}%%
flowchart LR
  subgraph W1A["Week 1 · Integrate (12-01 → 12-05)"]
    direction TB
    D1["12-01 ✅ DONE<br/>Telemetry tab + distance fusion<br/>+ Stage 2 docs"]
    D2["12-02 ★ CRITICAL<br/>Full system run, calibrate<br/>distance, power test"]
    D3["12-03<br/>Map demo area<br/>+ save waypoints"]
    D4["12-04 ★ CRITICAL<br/>Nav2 tuning + 10-run test<br/>R2 network pivot check"]
    D5["12-05 ★ CRITICAL<br/>Voice go_to_place end-to-end<br/>+ latency · R4 pivot check"]
    D1 --> D2 --> D3 --> D4 --> D5
  end
  subgraph W1B["Week 1 · Polish (12-06 → 12-07)"]
    direction TB
    D6["12-06<br/>Perception in demo area<br/>R1 nav pivot check"]
    D7["12-07 ★ CRITICAL<br/>Feature freeze, 3 rehearsals<br/>30-min battery · R5 check"]
    D6 --> D7
  end
  subgraph W2["Week 2 · Media & Demo (12-08 → 12-10)"]
    direction TB
    D8["12-08<br/>Record footage + benchmarks<br/>R3 cloud check"]
    D9["12-09<br/>Edit video, publish repo,<br/>community post, PR"]
    D10["12-10 ◆ MILESTONE<br/>Stage 3 demo"]
    D8 --> D9 --> D10
  end
  D5 --> D6
  D7 --> D8

  classDef done fill:#C8E6C9,stroke:#2E7D32,stroke-width:2px,color:#1F2A44
  classDef crit fill:#FFCDD2,stroke:#C62828,stroke-width:2px,color:#1F2A44
  classDef task fill:#BBDEFB,stroke:#1565C0,stroke-width:2px,color:#1F2A44
  classDef mile fill:#FFE0B2,stroke:#E65100,stroke-width:3px,color:#1F2A44
  class D1 done
  class D2,D4,D5,D7 crit
  class D3,D6,D8,D9 task
  class D10 mile
  style W1A fill:#E3F2FD,stroke:#1565C0,stroke-width:2px,color:#0D47A1
  style W1B fill:#F3E5F5,stroke:#6A1B9A,stroke-width:2px,color:#4A148C
  style W2 fill:#FFF3E0,stroke:#E65100,stroke-width:2px,color:#BF360C
  linkStyle default stroke:#7A869A,stroke-width:2px
```

Legend: green = done · red = critical path · blue = planned · orange = demo milestone.

| Day | Date | Tasks (~5 h) | Exit check (measurable) | Risk / pivot |
|---|---|---|---|---|
| D1 | **Tue 12-01** | ✅ Fix `ROS_DOMAIN_ID` (board 10 → 0). ✅ RDK X5 telemetry tab. ✅ Camera + LiDAR distance. ✅ Stage 2 documents. | `/rdk/status` reaches the web. Distance unit test passes. | R2 partly mitigated |
| D2 | Wed 12-02 | Full bring-up: `run_robot.sh` (RDK) + voice_control (PC). Check LiDAR orientation in RViz. Calibrate `CAM_X` / `CAM_HFOV` at 0.5 / 1 / 2 / 3 m. Measure 5 V rail sag with motors. Note battery capacity. | All topic rates within G10 on the PC. Distance error measured (G3 baseline). No brown-out on acceleration. | R4, R5 |
| D3 | Thu 12-03 | Map the demo area with SLAM Toolbox at low speed. Save map. Save 3–4 named waypoints (ห้องครัว / kitchen, ประตู / door, โต๊ะ / desk, จุดเริ่ม / start). | Map saved; loop closure OK. Waypoints in `<map>.waypoints.json`. | R1 |
| D4 | Fri 12-04 | Nav2 on LULU: verify footprint/radius 0.22 m, tune MPPI speed limits and goal tolerance. Run **10 trials** to "kitchen". **Network checkpoint.** | Success rate recorded (target ≥ 8/10). Topic-rate ratio PC/RDK ≥ 50 %. | **R2 pivot date** |
| D5 | Sat 12-05 | Voice → `go_to_place` end-to-end. Run the 20-command Thai test set. Measure voice→motion latency (20 keyword trials, 10 LLM trials) and stop latency (10 trials). **Perception checkpoint.** | G5, G6, G7, G9 measured. Distance error ≤ 20 cm, else pivot. | **R4 pivot date** |
| D6 | Sun 12-06 | Demo-area perception: "what do you see / how far" with people and a chair at known distances. Person recall test (G4). Tune greeting cooldown. **Navigation checkpoint.** | G4 measured. Nav success ≥ 6/10, else switch to the R1 fallback. | **R1 pivot date** |
| D7 | Mon 12-07 | **Feature freeze.** Write the demo script (≤ 3 min). 3 full rehearsals on battery. Bug fixes only. Optional CPU pinning if any core > 90 %. **Power checkpoint.** | 3/3 rehearsals complete. 30-min battery run (G12). RDK CPU ≤ 60 %, ≤ 75 °C (G11). | **R5 pivot date** |
| D8 | Tue 12-08 | **Record footage**: wide shot of the robot + phone-screen recording + RDK telemetry tab. Fill the benchmark table (resolution, model, FPS, CPU/BPU load, latency). Venue Internet check. **Cloud checkpoint.** | Raw clips for every demo step. Benchmark table complete. | **R3 pivot date** |
| D9 | Wed 12-09 | **Edit the video** (≤ 3 min, Thai speech with English subtitles). Upload (YouTube). Push the repo publicly. Community post. Fill `projects/ApiluckNoppkun-Project-ServiceRobotNav.md` and **open the PR**. Charge batteries. Pack spares. | Video link, repo link, post permalink and PR all live. | — |
| D10 | **Thu 12-10** | **Stage 3 demo.** Pre-flight 30 min before: batteries, router, `run_robot.sh`, topic rates, map loaded, initial pose, phone connected. | Demo done. Metrics screenshot saved. | — |

---

## Demo-day pre-flight checklist

- [ ] Batteries full (motor + logic). Spare battery charged.
- [ ] Router on. RDK X5, PC and phone on the same network. `ROS_DOMAIN_ID=0` on both machines.
- [ ] RDK X5: `~/lulugang/run_robot.sh`. The log shows the agent session established, LiDAR started and YOLO-BPU started.
- [ ] PC: `ros2 launch voice_control voice_control.launch.py`.
- [ ] Web RDK X5 tab: `/scan` ≥ 5 Hz, `/odom` ≥ 30 Hz, YOLO ≥ 9 FPS, temperature < 70 °C.
- [ ] Navigation tab: demo map loaded, initial pose set, waypoints visible.
- [ ] Test "หยุด" (stop) and the STOP button once before starting.

## Progress log

| Date | Done | Notes |
|---|---|---|
| 2026-12-01 | D1 complete | Board domain ID fixed. Telemetry + distance features. Stage 2 docs v1.0. |
| 2026-12-02 | Docs v1.1 | Gantt replaced by a high-contrast timeline diagram ([PNG](docs/images/roadmap_timeline.png)). |
