# Stage 3 — Launch: LULU, a voice-controlled service robot on RDK X5

LULU (ลูลู่) is an indoor 4-wheel mecanum robot. You talk to it from your phone browser, with no app to install, in Thai, English or Chinese. It can:

- drive on spoken commands ("เดินหน้า 1 เมตร", "slide left", "停")
- build a map with SLAM
- tell you what the camera sees and how far away each thing is
- **drive by itself to an object it has seen**, e.g. "ไปหาเก้าอี้" (go to the chair)

YOLO11n runs on the **RDK X5 BPU** at **18.9 FPS** on the live camera, which is the camera's own frame-rate limit. Each detection is fused with the LiDAR scan for distance.

![system flow](../stage2-build/docs/images/system_flow.png)

Architecture as built: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

**Videos:**
- Robot demo (7:59): https://youtu.be/MUv2hgpNYK8
- YOLO11n on the BPU vs the CPU, on the same board (2 min): https://www.youtube.com/watch?v=uJ1b2kp6LsA

## Contents

| Folder | Where it runs | Install it to | What it is |
|---|---|---|---|
| [`banhrdk/`](banhrdk/) | Host PC | `~/banhrdk` | `voice_control` ROS 2 package: web UI, ASR, intent/LLM, TTS, executor, Nav2/SLAM manager, YOLO fallback, behaviours. Also `sim/`, a 2D test world that needs no robot. |
| [`lulugang/`](lulugang/) | RDK X5 **and** PC | `~/lulugang` | Robot description, bringup, EKF and Nav2/SLAM configs. The RDK X5 part adds `run_robot.sh`, `docker/`, `yolo_bpu/` (BPU YOLO server, ROS relay, telemetry) and `udev/`. Also `yolo_compare`, a BPU vs CPU benchmark web app. |
| [`firmware/`](firmware/) | ESP32 | PlatformIO | micro-ROS base: mecanum IK, 4× wheel PID at 50 Hz, IMU, 200 ms command watchdog |
| [`docs/`](docs/) | — | — | Install, usage, interfaces, calibration, safety, known issues and recovery |
| [`evidence/`](evidence/) | — | — | Benchmark and test results |

## Documentation

| Document | Contents |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Stage 3 architecture as built: where each workload runs, voice → action paths, **multi-sensor timing**, changes since Stage 2 |
| [docs/INSTALL_RDK.md](docs/INSTALL_RDK.md) | RDK X5: OS, Docker image, udev, workspace build, BPU model check |
| [docs/INSTALL_PC.md](docs/INSTALL_PC.md) | Host PC: ROS 2 Jazzy, Nav2/SLAM, Python venv, web UI build, API keys, HTTPS |
| [docs/FIRMWARE_ESP32.md](docs/FIRMWARE_ESP32.md) | Build and flash the ESP32 firmware |
| [docs/USAGE.md](docs/USAGE.md) | Every way to use the robot: voice commands, web tabs, mapping, object navigation, follow-me, languages, simulator, benchmark app, data analyzer |
| [docs/INTERFACES.md](docs/INTERFACES.md) | Hardware wiring, network, ROS 2 topics/actions, UDP, WebSocket |
| [docs/CALIBRATION.md](docs/CALIBRATION.md) | Wheels/PID, LiDAR orientation, camera position/FOV, distance check |
| [docs/SAFETY.md](docs/SAFETY.md) | Speed limits, E-stop layers, watchdogs, safe shutdown |
| [docs/KNOWN_ISSUES_RECOVERY.md](docs/KNOWN_ISSUES_RECOVERY.md) | Known issues and step-by-step recovery |
| [docs/RESULTS.md](docs/RESULTS.md) | Benchmark table and measured goals (G1–G12 from Stage 2) |
| [docs/PLAN_VS_ACTUAL.md](docs/PLAN_VS_ACTUAL.md) | Stage 2 plan compared with what was delivered |
| [docs/LESSONS_LEARNED.md](docs/LESSONS_LEARNED.md) | Tips for other RDK X5 builders: CPU governor vs BPU FPS, throttle aliasing, hotspot bandwidth, udev |

## Quick Start

This assumes everything is already installed (see the three install guides above).

### 1. Clone

```bash
git clone https://github.com/banh0001/RDK-Dream-Keeper-Winter-2026-APILUCK-NOPPKUN.git
cd RDK-Dream-Keeper-Winter-2026-APILUCK-NOPPKUN/stage3-launch
```

### 2. Build

```bash
# RDK X5: builds inside the Docker image
~/lulugang/run_robot.sh --build

# PC
cd ~/lulugang && /usr/bin/colcon build --symlink-install
cd ~/banhrdk  && /usr/bin/colcon build --symlink-install
```

### 3. Launch

```bash
# Terminal 1 — RDK X5 (ssh sunrise@<rdk-ip>)
~/lulugang/run_robot.sh            # base + EKF + LiDAR + YOLO on BPU + telemetry

# Terminal 2 — PC
source ~/lulugang/install/setup.bash && source ~/banhrdk/install/setup.bash
ros2 launch voice_control voice_control.launch.py
```

On the phone, open `https://<pc-ip>:8443`. Accept the self-signed certificate. Hold the mic button and speak.

### 4. Stop

| Situation | Action |
|---|---|
| Emergency | Press **■ STOP** on the web page, or say "หยุด" / "stop" / "停". If that is not enough, use the **hardware switch on the 12 V motor rail**. |
| Normal shutdown | Press `Ctrl+C` in Terminal 2 (PC), then in Terminal 1 (RDK X5). The firmware stops the wheels within 200 ms of the last command. |

### 5. Recovery

| Symptom | Fix |
|---|---|
| `Can not start scan: 80008000` (LiDAR) | `Ctrl+C`, wait 10 s, then run `run_robot.sh` again |
| RDK tab says "disconnected" | Check the Wi-Fi, then `ros2 topic hz /rdk/status` on the PC |
| Nav2 does not start | `nav_node` restarts it after 45 s. Otherwise press **นำทาง** again. |

Full list: [docs/KNOWN_ISSUES_RECOVERY.md](docs/KNOWN_ISSUES_RECOVERY.md).

**No robot?** Run the whole voice and navigation stack in the 2D simulator:

```bash
~/banhrdk/sim/sim_nav.sh
```

See [banhrdk/sim/README.md](banhrdk/sim/README.md).

## License

- **MIT** ([LICENSE](LICENSE)) covers all of the author's code: `banhrdk/`, all of `lulugang/` (the ROS packages, `run_robot.sh`, `docker/`, `yolo_bpu/`, `udev/`, `yolo_compare`), and `firmware/config`.
- **Apache-2.0** covers two adapted parts:
  - the ESP32 base firmware in `firmware/main`, adapted from [linorobot2_hardware](https://github.com/linorobot/linorobot2_hardware) by Juan Miguel Jimeno;
  - five Gazebo/sensor xacro macros in `lulugang_description`, listed in its `NOTICE`.

  Each of these files keeps its license header.
- **Third-party** components keep their own licenses:
  - bundled: I2Cdev/MPU6050 (MIT) and the PJRC Encoder library;
  - downloaded at install time: YOLO11n (AGPL-3.0), the D-Robotics BPU model and samples, and the Typhoon and MMS models.

Details: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

No API keys, Wi-Fi credentials, device serials or model binaries are in this repository.
