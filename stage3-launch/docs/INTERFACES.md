# Interfaces

## 1. Hardware

Bill of materials with prices: [stage2-build/docs/BOM.md](../../stage2-build/docs/BOM.md).
Hardware topology and wiring diagram: [stage2-build/docs/ARCHITECTURE.md §1](../../stage2-build/docs/ARCHITECTURE.md#1-hardware-topology) ([PNG](../../stage2-build/docs/images/hardware_topology.png)).


| Link | From → To | Details |
|---|---|---|
| USB serial, 921600 baud (CP2102) | ESP32 ↔ RDK X5 | micro-ROS. RDK X5 USB port 1.2 → `/dev/lulu_base` |
| USB serial, 115200 baud (CP2102) | RPLidar A1 → RDK X5 | USB port 1.4 → `/dev/lulu_lidar` |
| USB UVC | Orbbec Astra Pro HD RGB → RDK X5 | `/dev/video0`, 640×480, 30 fps (MJPG) |
| I²C (SDA 21, SCL 22) | MPU6050 → ESP32 | IMU |
| GPIO PWM/DIR + quadrature | ESP32 ↔ 4× Cytron MD10C + IG32E encoders | Pin map in `firmware/config/lulu_robot.h` |
| Power | 2× 12 V Li-ion | 12 V motor rail (with a hardware E-stop switch) · 12 V→5 V/5 A buck for the RDK X5 |

## 2. Network

| What | Port / transport | Note |
|---|---|---|
| ROS 2 DDS between the RDK X5 and the PC | Fast DDS UDP, `ROS_DOMAIN_ID=0`, `ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET` | Same Wi-Fi network |
| BPU server → ROS relay (RDK X5, localhost) | UDP 5600 (detections JSON), 5601 (JPEG frames) | `yolo_bpu_server.py` → `yolo_relay.py` |
| Phone → PC web UI | HTTPS/WSS **8443** | self-signed certificate (see INSTALL_PC §7) |
| Web 3D view → rosbridge | `wss://<pc>:8443/rosbridge` → `127.0.0.1:9090` | proxied by `web_server`; not exposed on the LAN |
| `yolo_compare` web app | HTTP 8090 on the RDK X5 | benchmark only |

## 3. ROS 2 topics

### RDK X5

| Topic | Type | Rate | Publisher |
|---|---|---|---|
| `/odom/unfiltered` | `nav_msgs/Odometry` | ~40 Hz | ESP32 (`lulu_robot_base_node`) |
| `/imu/data` | `sensor_msgs/Imu` | ~40 Hz | ESP32 |
| `/motor/rpm`, `/motor/ticks` | debug | — | ESP32 |
| `/odom` + TF `odom→base_footprint` | `nav_msgs/Odometry` | ~30 Hz | `ekf_filter_node` (robot_localization) |
| `/scan` | `sensor_msgs/LaserScan` | 5.5–10 Hz | `sllidar_node` |
| `/tf_static`, `/robot_description` | — | latched | `robot_state_publisher` |
| `/yolo/detections` | `std_msgs/String` (JSON) | ~19 Hz | `yolo_relay` (BPU) |
| `/yolo/detections_msg` | `vision_msgs/Detection2DArray` | ~19 Hz | `yolo_relay` |
| `/yolo/status` | `std_msgs/String` (JSON) | 1 Hz | `yolo_relay` |
| `/image_raw/compressed` | `sensor_msgs/CompressedImage` | 10 Hz | `yolo_relay` |
| `/rdk/status` | `std_msgs/String` (JSON: cpu, mem, temp, yolo, topics) | 1 Hz | `rdk_monitor` |

**`/yolo/detections` JSON:**

```json
{"stamp": 0.0, "w": 640, "h": 480, "ms": 23.5,
 "dets": [{"cls": 56, "name": "chair", "conf": 0.81, "box": [x1, y1, x2, y2], "dist": 1.42, "dist_src": "lidar", "bearing": 0.12}]}
```

`dist`, `dist_src` and `bearing` are added by `yolo_relay` from the LiDAR, or estimated from the object's size.

### PC

| Topic / action | Type | Meaning |
|---|---|---|
| `/voice/audio` | `std_msgs/Int16MultiArray` | One utterance of PCM audio, 16 kHz mono |
| `/voice/text` | `std_msgs/String` | Recognised or typed text |
| `/voice/lang` | `std_msgs/String` (latched) | `th` / `en` / `zh` |
| `/voice/intent` | `std_msgs/String` (JSON) | `{"action","dir","dist","angle","speed","target","name","source","id","text"}` |
| `/voice/reply`, `/voice/reply_audio` | String / UInt8MultiArray (WAV) | The robot's answer |
| `/voice/status`, `/voice/asr_status`, `/voice/tts_status` | String (JSON) | State shown on the web page |
| `/voice/stop` | `std_msgs/Empty` | Immediate stop, bypasses ASR/LLM |
| `/nav/cmd` → `/nav/state` (latched) | String (JSON) | Map/navigation commands and state from `nav_node` |
| `/nav/odom_in_map`, `/objects/state` | PoseStamped / String | Robot pose on the map; remembered objects |
| `navigate_to_pose` | `nav2_msgs/action/NavigateToPose` | `nav_node` → Nav2 |
| `/map`, `/global_costmap/costmap`, `/plan` | Nav2 / SLAM Toolbox | Shown on the web page through rosbridge |

### Velocity priority (`twist_mux` → `/cmd_vel` → ESP32)

| Source topic | Priority | Timeout |
|---|---|---|
| `/e_stop` (`std_msgs/Bool`, lock) | **255** | — |
| `cmd_vel_joy` | 100 | 0.5 s |
| `cmd_vel_key` | 90 | 0.5 s |
| `cmd_vel_voice` (executor) | 50 | 0.5 s |
| `cmd_vel_follow` (behavior_node) | 40 | 0.5 s |
| `cmd_vel_auto` (Nav2) | 10 | 0.5 s |

## 4. Web socket (phone ↔ `web_server`)

The phone and `web_server` talk over one WebSocket at `wss://<pc>:8443/ws`.

| Direction | Message |
|---|---|
| Phone → PC | Binary: PCM 16 kHz audio |
| Phone → PC | JSON `{type: "text" \| "stop" \| "lang" \| "nav" \| ...}` |
| PC → phone | JSON `{type: "intent" \| "status" \| "asr" \| "tts" \| "reply" \| "yolo_status" \| "rdk" \| "lang" \| "nav"}` |
| PC → phone | Reply audio (WAV) |

## 5. Files

| Path (PC) | Content |
|---|---|
| `~/maps/<name>.yaml` / `.pgm` | Occupancy map |
| `~/maps/<name>.posegraph` / `.data` | SLAM Toolbox pose graph (for continuing a map) |
| `~/maps/<name>.waypoints.json` | Named places `{name: {x, y, yaw}}` |
| `~/maps/<name>.objects.json` | Objects seen by YOLO on this map |
| `~/.config/voice_control/` | API key files, HTTPS certificate, language choice |
