# RDK Dream Keeper Challenge — 2026 Winter

**Participant:** Apiluck Noppkun (Bruce) · [@banh0001](https://github.com/banh0001)

**Hardware:** D-Robotics RDK X5 · Orbbec Astra Pro HD camera · RPLidar A1 2D LiDAR · ESP32 (micro-ROS) · 4-wheel mecanum base

**Challenge:** [Robotics Dream Keeper Challenge 2026 Winter](https://github.com/D-Robotics/Robotics-Dream-Keeper-Challenge-Winter)

My journey on D-Robotics RDK X5 — from first boot to an on-device AI robot.

**Project:** Service Robot Kit for Autonomous Navigation on RDK X5 — **LULU (ลูลู่)**, a Thai voice-controlled mecanum robot

## Progress

| Stage | Window | Status | Details |
| --- | --- | --- | --- |
| Stage 1 — Ignite | Nov 1–10, 2026 | ✅ Completed | [`stage1-ignite/`](stage1-ignite/) |
| Stage 2 — Build | Nov 11–26, 2026 | ✅ Completed | [`stage2-build/`](stage2-build/) · entry document: [PROPOSAL.md](stage2-build/PROPOSAL.md) |
| Stage 3 — Launch | Nov 27 – Dec 15, 2026 | 🔄 In progress | [`stage3-launch/`](stage3-launch/) · [demo video](https://youtu.be/MUv2hgpNYK8) · [BPU vs CPU video](https://www.youtube.com/watch?v=uJ1b2kp6LsA) |

---

## Stage 1 — Ignite: Power On Your AI Robot's Brain

| Challenge | What I did | Interface / tool |
| --- | --- | --- |
| 1. Board bring-up | Flashed RDK OS 3.5.0 (desktop), connected over USB Type-C + Wi-Fi, SSH from Windows | RDK Studio Flasher · Wi-Fi · SSH |
| 2. Sensor explorer | Captured 1280×720 frames from an Orbbec Astra Pro HD | USB (UVC) `/dev/video0` |
| 3. First AI task | YOLOv5s object detection on the BPU with the live camera feed, run headless over SSH | BPU · `hbm_runtime` |

Full steps, commands, dependencies and troubleshooting: **[stage1-ignite/README.md](stage1-ignite/README.md)**

### Screenshot A — Flash → Wi-Fi → SSH
![Flash, Wi-Fi and SSH evidence](stage1-ignite/images/A_flash_ssh.png)

### Screenshot B — Camera (Orbbec Astra Pro HD over USB)
![Camera sensor evidence](stage1-ignite/images/B_camera.png)

### Screenshot C — YOLO object detection on the BPU
![YOLO detection evidence](stage1-ignite/images/C_yolo.png)

### Quick reproduce

```bash
# SSH into the board
ssh root@192.168.128.10

# Camera check
v4l2-ctl --list-devices

# YOLO on the live USB camera (headless copy, see stage1-ignite/README.md)
cd /app/pydev_demo/07_usb_camera_sample
timeout 20 python3 -u /root/evidence/yolo_headless.py
```

---

## Stage 2 — Build: Design Your Own Intelligent Robot

LULU is an indoor 4-wheel mecanum robot that you control by speaking Thai into your own phone browser (no app). It can drive on command, go to named places on a saved map with Nav2, and say what it sees and how far away it is. YOLO11n runs on the RDK X5 BPU (measured 9.6 FPS, 26–35 ms/frame), and each detection is fused with the LiDAR scan. An ESP32 with micro-ROS runs mecanum IK and 4× PID at 50 Hz. Nav2, SLAM Toolbox and the voice/web stack run on a host PC, and Thai ASR + LLM use the Typhoon API with an offline keyword fallback.

| Challenge | Document |
| --- | --- |
| 1. Concept & Application Design | [CONCEPT.md](stage2-build/docs/CONCEPT.md) — scenario, users, core AI, innovation, 12 measurable goals |
| 2. AI System Architecture | [ARCHITECTURE.md](stage2-build/docs/ARCHITECTURE.md) — system flow, module design, compute allocation, ROS 2 graph, core-affinity table |
| 3. Engineering Plan | [BOM.md](stage2-build/docs/BOM.md) · [ROADMAP.md](stage2-build/ROADMAP.md) · [RISKS.md](stage2-build/docs/RISKS.md) · [PROJECT_STRUCTURE.md](stage2-build/docs/PROJECT_STRUCTURE.md) |

### System flow
![LULU system flow](stage2-build/docs/images/system_flow.png)

---

## Hardware

| Item | Details |
| --- | --- |
| Board | D-Robotics RDK X5 (8× Cortex-A55, 10 TOPS BPU) |
| OS | RDK OS 3.5.0, Ubuntu 22.04 · ROS 2 Jazzy in Docker |
| Storage | 64 GB microSD |
| Camera | Orbbec Astra Pro HD (RGB stream → YOLO11n on BPU) |
| LiDAR | Slamtec RPLidar A1 (SLAM, Nav2, distance fusion) |
| Low-level controller | ESP32 + micro-ROS · MPU6050 IMU |
| Drive | 4× IG32E-100K gear motors with encoders · 4× Cytron MD10C · 100 mm mecanum wheels |
| Power | 2× Li-ion 12 V packs · 12 V → 5 V / 5 A buck for the RDK X5 |
| Host PC | Ubuntu 24.04 + ROS 2 Jazzy (Nav2, SLAM, voice/web) · Windows 11 + RDK Studio for flashing |

Full list with suppliers and prices: [stage2-build/docs/BOM.md](stage2-build/docs/BOM.md)

## Repository layout

```
.
├── README.md            # this page
├── LICENSE
├── stage1-ignite/
│   ├── README.md        # full Stage 1 guide
│   ├── images/          # Screenshot A, B, C
│   ├── evidence/        # logs and raw images from the board
│   └── scripts/         # camera capture script
└── stage2-build/
    ├── README.md        # Stage 2 index
    ├── PROPOSAL.md      # entry document (Challenges 1–3)
    ├── ROADMAP.md       # daily plan to the Stage 3 demo
    ├── docs/            # CONCEPT, ARCHITECTURE, BOM, RISKS, PROJECT_STRUCTURE, images/
    └── projects/        # showcase file for the challenge PR
```

## Links

- Video Stage 1 in YouTube : [link_Here](https://www.youtube.com/watch?v=c4Peek3lHeY)
- Discord Stage 1 check-in: [personal thread_Here](https://discord.com/channels/1300358874280230994/1563152274644144208)
- Showcase PR: [#Here](https://github.com/D-Robotics/Robotics-Dream-Keeper-Challenge-Winter/pull/3)
- Stage 2 proposal: [stage2-build/PROPOSAL.md](stage2-build/PROPOSAL.md)

## License

My own files are released under the [MIT License](LICENSE).
D-Robotics sample code and models are referenced, not redistributed, and remain under their original licenses.
