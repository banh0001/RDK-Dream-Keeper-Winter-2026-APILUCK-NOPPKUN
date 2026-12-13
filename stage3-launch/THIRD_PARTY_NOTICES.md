# Third-party notices

The author's own code is released under the MIT License ([LICENSE](LICENSE)). The components below keep their original licenses.

## Included in this folder (adapted or bundled)

| Component | Where | License | Copyright |
|---|---|---|---|
| linorobot2_description: 5 Gazebo/sensor xacro macros | `lulugang/src/lulugang_description/urdf/{controllers,sensors}` (listed in its `NOTICE`) | Apache-2.0 | Juan Miguel Jimeno and contributors |
| slam_toolbox default mapper parameters | `lulugang/src/lulugang_navigation/config/slam.yaml` | LGPL-2.1 (slam_toolbox) | Steve Macenski / Samsung Research |
| linorobot2_hardware (kinematics, PID, odometry, motor and IMU interfaces, firmware main loop) | `firmware/main/src`, `firmware/main/lib/{kinematics,pid,odometry,motor,imu}` (file headers) | Apache-2.0, full text in `firmware/LICENSE-APACHE-2.0` | Juan Miguel Jimeno; modifications © 2026 Apiluck Noppkun |
| I2Cdev / MPU6050 driver | `firmware/main/lib/imu/MPU6050.*`, `helper_3dmath.h` | MIT, full text inside each file | Jeff Rowberg |
| PJRC Encoder library | `firmware/main/lib/encoder` | MIT-style, see the file header | PJRC.COM, LLC, Paul Stoffregen |

Changes to the Apache-2.0 files: renamed for LULU, mecanum parameters, ESP32 pin map, ROS 2 Jazzy, micro-ROS serial transport, Thai/telemetry additions.

## Downloaded or used at runtime (not redistributed here)

| Component | Used by | License |
|---|---|---|
| D-Robotics RDK OS, `hbm_runtime`, `/app/pydev_demo` samples, `yolo11n_detect_bayese_640x640_nv12.bin` (RDK Model Zoo) | `lulugang/yolo_bpu`, `yolo_compare` | D-Robotics terms |
| Ultralytics YOLO11n weights (`yolo11n.pt` / `.onnx`) | PC `yolo_node`, `yolo_compare` CPU path | AGPL-3.0 |
| Typhoon ASR realtime (`typhoon-ai/typhoon-asr-realtime`) | `asr_node` | CC-BY-4.0 |
| Typhoon Whisper turbo | `asr_node` fallback | MIT |
| OpenAI Whisper small | `asr_node` (EN/ZH) | MIT |
| Meta MMS-TTS Thai (`facebook/mms-tts-tha`) | `tts_node` offline voice | CC-BY-NC-4.0 (non-commercial) |
| Typhoon API / Anthropic API | `intent_node` LLM path | Each provider's terms (needs your own key) |
| Slamtec `sllidar_ros2` | RDK X5 LiDAR driver (cloned at install) | BSD-2-Clause |
| micro-ROS agent (Docker image `microros/micro-ros-agent:jazzy`) | RDK X5 | Apache-2.0 |
| ROS 2 Jazzy, Nav2, SLAM Toolbox, robot_localization, twist_mux, rosbridge | PC / RDK X5 | Apache-2.0 / LGPL-2.1 (SLAM Toolbox) / BSD |
| three.js, roslib (web UI, via npm) | `web_ui` | MIT / BSD |
