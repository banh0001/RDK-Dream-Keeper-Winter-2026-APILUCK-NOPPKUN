# Service Robot Kit for Autonomous Navigation on RDK X5

**LULU (ลูลู่)** — a Thai voice-controlled 4-wheel mecanum robot (Stage 2 design, built on the Stage 1 bring-up).

<!-- Version 1.1 · 2026-12-02 -->

- **Participant:** Apiluck Noppkun (Bruce) · [@banh0001](https://github.com/banh0001)
- **Stage completed:** 2
- **Repository:** https://github.com/banh0001/RDK-Dream-Keeper-Winter-2026-APILUCK-NOPPKUN
- **Demo video:** Stage 1 evidence (screenshots): https://github.com/banh0001/RDK-Dream-Keeper-Winter-2026-APILUCK-NOPPKUN/blob/main/stage1-ignite/images/C_yolo.png — Stage 3 video planned for 2026-12-09
- **Community post:** https://discord.com/channels/1300358874280230994/1563152274644144208
- **License:** MIT

## Summary

LULU (ลูลู่) is a four-wheel mecanum indoor robot built on the D-Robotics RDK X5, and it is controlled by spoken Thai. The problem: most service-robot demos assume English, a dedicated microphone and a technical operator. LULU lets any Thai speaker control it from their own smartphone browser. They hold a button and say "go forward one metre", "go to the kitchen" or "what do you see?", and the robot answers in Thai.

The robot runs YOLO11n on the RDK X5 BPU at about 9.6 FPS (26–35 ms per frame) on the Orbbec Astra Pro RGB stream. Each detection is fused with the RPLidar A1 scan, so the robot can state how many metres away each person or object is, not just that it exists.

An ESP32 running micro-ROS handles mecanum kinematics and four PID wheel loops at 50 Hz. The RDK X5 runs the micro-ROS agent, EKF, LiDAR driver, vision bridge and live telemetry in a ROS 2 Jazzy container. Nav2, SLAM Toolbox and the voice/web stack run on a host PC. Thai ASR and an LLM agent with robot tools use the Typhoon API, and a keyword parser keeps core commands working offline.

Stage 2 delivers the full design (concept, architecture, compute allocation, BOM, roadmap and risks) on top of an already working robot base, vision pipeline and voice interface. Stage 3 (demo on 2026-12-10) targets voice navigation to saved places with measured success rate, latency and distance accuracy.

## Technical Highlights

- **Board:** RDK X5. The BPU runs YOLO11n (640×640, NV12, INT8 `.bin`). 8× Cortex-A55 run the sensor fusion and bridges. ROS 2 Jazzy in Docker on Ubuntu 22.04.
- **AI models:**
  - YOLO11n detection (80 COCO classes, Thai labels) on the BPU
  - Typhoon Thai ASR and Typhoon LLM with function calling (cloud)
  - Thai TTS (gTTS / MMS-TTS-tha)
- **Sensors:**
  - RPLidar A1 (~10 Hz)
  - Orbbec Astra Pro RGB 640×480
  - MPU6050 IMU
  - 4× quadrature encoders (IG32E-100K motors, Cytron MD10C drivers)
- **Perception fusion:** camera bearing + LiDAR points give a metric distance for each detection. Class-size fallback for objects outside the LiDAR plane.
- **ROS 2 graph:**
  - ESP32 micro-ROS → agent → EKF (`/odom`) + sllidar (`/scan`) + `yolo_bpu_relay` (`/yolo/detections`) + `rdk_monitor` (`/rdk/status`) on the RDK X5
  - `web_server` / `asr_node` / `intent_node` / `tts_node` / `nav_node` + Nav2 + SLAM Toolbox on the PC
  - `twist_mux` arbitrates joystick > keyboard > voice > follow > Nav2, with an e-stop lock
- **Metrics (measured so far):**
  - YOLO11n on BPU: 9.6 FPS, 26–35 ms per frame
  - `/odom` ≈ 40 Hz, `/scan` ≈ 10 Hz
  - RDK X5 idle with the stack: CPU ≈ 13 %, 57 °C
- **Interface:** HTTPS web app on any phone, showing:
  - push-to-talk
  - 3D digital twin from the URDF
  - camera with YOLO boxes and distances
  - LiDAR view and map/navigation tab
  - live RDK X5 telemetry (CPU per core, BPU load, temperature, FPS, sensor Hz)

## Benchmarks

| Resolution | Model | FPS | Inference latency | CPU load (RDK X5) | BPU load |
|---|---|---|---|---|---|
| 640×480 camera → 640×640 input | YOLO11n detect, INT8, NV12 | 9.6 | 26–35 ms | TBD (full-demo measurement on 2026-12-08) | TBD |

## Links & Evidence

- Stage 2 proposal: [PROPOSAL.md](https://github.com/banh0001/RDK-Dream-Keeper-Winter-2026-APILUCK-NOPPKUN/blob/main/stage2-build/PROPOSAL.md)
- Architecture diagrams: [docs/ARCHITECTURE.md](https://github.com/banh0001/RDK-Dream-Keeper-Winter-2026-APILUCK-NOPPKUN/blob/main/stage2-build/docs/ARCHITECTURE.md) (Mermaid) and PNGs in [docs/images/](https://github.com/banh0001/RDK-Dream-Keeper-Winter-2026-APILUCK-NOPPKUN/tree/main/stage2-build/docs/images)
- Screenshot album: TBD
- Benchmarks: TBD (to be filled on 2026-12-08)
- License: MIT (own code); D-Robotics samples/models and vendored drivers keep their original licenses

---

I agree that this showcase document may be used by the Robotics Dream Keeper Challenge organizers as described in the official README (promotion, judging, and archives).
