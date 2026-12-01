# LULUGANG MECANUM — Risk Analysis (Challenge 3)

| Field | Value |
|---|---|
| Document | `docs/RISKS.md` |
| Version | 1.0 |
| Date | 2026-12-01 |
| Horizon | Until the Stage 3 demo on 2026-12-10 |

Scoring: **Likelihood** (L) and **Impact** (I) from 1 (low) to 3 (high). **Score = L × I.** Each risk has a **pivot trigger**: a measurable condition plus a date. If the trigger fires, the fallback plan replaces the original plan with no further debate.

---

## Summary

| ID | Risk | L | I | Score | Pivot decision date |
|---|---|---|---|---|---|
| R1 | Real-robot navigation unreliable (Nav2 + SLAM on mecanum) | 3 | 3 | **9** | 2026-12-06 |
| R2 | Network / DDS between RDK X5, PC and phone | 2 | 3 | **6** | 2026-12-04 |
| R3 | Cloud ASR/LLM unavailable or slow at the venue | 2 | 3 | **6** | 2026-12-08 |
| R4 | Perception accuracy (distance error, false detections, no depth) | 2 | 2 | **4** | 2026-12-05 |
| R5 | Hardware / power failure (brown-out, USB port swap, motor/encoder fault) | 2 | 3 | **6** | 2026-12-07 |

A sixth, cross-cutting risk is **schedule**: one developer, about 5 h/day, about 45 h total. It is handled by the MVP-first cut list in [ROADMAP.md](../ROADMAP.md#feature-priority-and-cut-list).

---

## R1 — Real-robot navigation unreliable

| | |
|---|---|
| Description | Nav2 (NavFn + MPPI) and SLAM Toolbox were tuned on a different mecanum base and in simulation. On LULU, mecanum wheel slip, odometry drift and a recently re-oriented LiDAR mount (URDF yaw changed 2026-12-01) can make localisation drift or make goals fail. |
| Indicators | Voice-navigation success < 80 % (goal G8). AMCL pose jumps > 0.3 m. Robot oscillates near the goal. Recoveries trigger often. |
| Mitigation | 1) Verify LiDAR orientation and TF in RViz before mapping (Day 2). 2) Map a small, feature-rich demo area (≤ 5 × 8 m) at low speed. 3) Lower the MPPI max speed and widen goal tolerance (currently 0.25 m / 0.25 rad). 4) Keep 2–4 waypoints on short, open routes. 5) Re-set the initial pose from the web UI before each run. |
| **Pivot trigger** | By **2026-12-06**: fewer than **6/10** successful runs to the "kitchen" waypoint. |
| Fallback | Demo uses **2 waypoints only** on a straight, open route. If that also fails, replace autonomous navigation with **voice-commanded motion primitives** ("go forward 1 metre", "turn right 90°"). These already work through `executor_node` and are shown on the web map. |

## R2 — Network / DDS between RDK X5, PC and phone

| | |
|---|---|
| Description | The robot stack (RDK X5) and the Nav2/voice stack (PC) talk over Wi-Fi via Fast DDS. Earlier failures: wrong `ROS_DOMAIN_ID` (10 vs 0) silently hid all camera/LiDAR topics, and a Humble/Jazzy mix crashed the agent. A phone hotspot adds latency and can drop. |
| Indicators | `/rdk/status` tab shows "no data". `/scan` or `/odom` < 5 Hz on the PC while the RDK reports a normal rate. Nav2 TF timeouts. |
| Mitigation | 1) Single distro (Jazzy) everywhere. `ROS_DOMAIN_ID=0` fixed in the board's `~/.bashrc` and in `run_robot.sh`. 2) Use a dedicated router (not a phone hotspot) for the demo. 3) Avoid streaming the camera unless someone is viewing it. JPEG is published only when subscribed. 4) Pre-flight script: check topic rates from the PC. |
| **Pivot trigger** | By **2026-12-04**: `/scan` or `/odom` rate on the PC is < **50 %** of the rate on the RDK for more than 10 s, in 2 of 3 test sessions. |
| Fallback | Connect the PC and RDK X5 by **Ethernet cable** (robot tethered for the demo). If tethering is not acceptable, move the time-critical consumer (Nav2 controller) onto the RDK X5 and keep only the voice/web stack on the PC. |

## R3 — Cloud ASR/LLM unavailable or slow

| | |
|---|---|
| Description | Thai ASR and the LLM agent use the Typhoon cloud API (free tier: 200 req/min, 8192 tokens). Venue Internet may be missing, slow or blocked. |
| Indicators | ASR status = error. Voice→motion latency > 4 s (goals G5/G6). HTTP 429 or timeouts. |
| Mitigation | 1) **Keyword parser** handles all core commands offline and instantly: move, turn, strafe, stop, dance, go to place. 2) Offline TTS fallback (MMS-TTS-tha). 3) Typed commands in the web UI if ASR fails. 4) Short LLM history (3500 chars) and retry on 429. 5) Bring a phone with mobile data as the backup uplink. |
| **Pivot trigger** | By **2026-12-08** (venue check / rehearsal): median ASR latency > **2 s**, or any outage > 1 min. |
| Fallback | Demo script uses **only keyword-path commands** (no free conversation). Typed input is shown as the backup. The LLM conversation segment is cut from the demo video, or shown as a pre-recorded clip. |

## R4 — Perception accuracy

| | |
|---|---|
| Description | Distance comes from camera bearing + LiDAR, because the Astra Pro depth stream is not usable on the board (OpenNI2 does not enumerate the Orbbec device). Camera position (`CAM_X`, default 0.15 m) and horizontal FOV (`CAM_HFOV`, default 60°) are not yet calibrated. Objects above or below the LiDAR plane fall back to a coarse size estimate. YOLO11n may mislabel objects. |
| Indicators | Distance error > 10 cm at 0.5–3 m (goal G3). Person recall < 90 % (goal G4). Robot "sees" objects that are not there during the demo. |
| Mitigation | 1) Calibrate `CAM_X` / `CAM_HFOV` with a tape measure at 0.5 / 1 / 2 / 3 m (Day 2). 2) Report LiDAR-based distances to 2 decimals and size-based ones as "≈" in UI and speech. 3) Confidence threshold 0.4 for spoken descriptions and 0.5 for greetings. 4) Demo with people and large objects (chair, box) that cross the LiDAR plane. |
| **Pivot trigger** | By **2026-12-05**: mean LiDAR-fused distance error > **20 cm** after calibration, or person recall < **80 %**. |
| Fallback | Speak only **coarse range bands** ("close / about 1 m / far") and side (left/centre/right), which is the previous working behaviour. Install the Orbbec SDK for depth only if the error is caused by the LiDAR geometry and there is time left (unlikely before 12-10). |

## R5 — Hardware / power failure

| | |
|---|---|
| Description | The RDK X5 and all USB devices (ESP32, LiDAR, camera) share one 5 V / 5 A buck converter. Motor current spikes on the 12 V Li-ion packs can cause a brown-out or reboot. The ESP32 and LiDAR use identical CP2102 serials, so a cable moved to another USB port swaps device names. Mechanical issues (loose mecanum rollers, encoder wiring) are also possible. |
| Indicators | RDK X5 reboots or USB devices disconnect when motors start. `/dev/lulu_base` missing. One wheel's RPM ≠ setpoint in `/motor/rpm`. |
| Mitigation | 1) udev rules by **physical USB port path**. Ports are labelled on the robot. 2) Measure 5 V rail sag during acceleration (Day 2). 3) Keep a fully charged spare battery. Run a 30-min battery test (goal G12). 4) Soft acceleration limits in Nav2 / executor. 5) Spare ESP32 flashed with the same firmware (`scripts/upload.sh`). |
| **Pivot trigger** | By **2026-12-07**: any RDK X5 reboot or USB disconnect during a 30-min rehearsal. |
| Fallback | Power the RDK X5 from a **separate battery / USB-PD power bank** (isolated from the motor rail), and add a powered USB hub for the peripherals. If a motor or driver fails: swap in a spare, or limit the demo to motions that still work. |

---

## Risk review log

| Date | Change |
|---|---|
| 2026-12-01 | v1.0. Baseline risks. R2 partially mitigated (domain ID fixed, Jazzy everywhere). R4 changed from "no distance" to "uncalibrated distance" (fusion implemented). |
