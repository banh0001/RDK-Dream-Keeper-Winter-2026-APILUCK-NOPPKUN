# Install — RDK X5

The RDK X5 runs:
- the micro-ROS agent (ESP32 link)
- EKF
- robot_state_publisher
- the RPLidar driver
- **YOLO11n on the BPU**
- the telemetry node

Everything except the BPU server runs in a ROS 2 Jazzy Docker container. The BPU server runs on the host, because `hbm_runtime` is only installed there.

Tested setup:
- RDK OS 3.5.0 (Ubuntu 22.04.5)
- Docker 29.1.3
- Python 3.10.12
- `hbm_runtime` 3.0.9
- OpenCV 4.11.0
- NumPy 1.26.4

## 0. Hardware

Build the robot from the [BOM](../../stage2-build/docs/BOM.md). Wire it as shown in the [hardware topology](../../stage2-build/docs/images/hardware_topology.png) and the table in [INTERFACES.md §1](INTERFACES.md#1-hardware). Flash the ESP32 first: [FIRMWARE_ESP32.md](FIRMWARE_ESP32.md).

## 1. Flash RDK OS and log in

1. Flash RDK OS 3.5.0 with RDK Studio. See [stage1-ignite/README.md](../../stage1-ignite/README.md).
2. Join the same Wi-Fi as the PC, then `ssh sunrise@<rdk-ip>`.

## 2. Docker

```bash
sudo apt update && sudo apt install -y docker.io git rsync
sudo usermod -aG docker $USER     # optional. run_robot.sh uses sudo docker anyway.
```

## 3. Copy the workspace

On the PC:

```bash
rsync -av --exclude build --exclude install --exclude log \
  ~/rdk-dream-keeper/stage3-launch/lulugang/ sunrise@<rdk-ip>:~/lulugang/
```

On the RDK X5, add the LiDAR driver, which is third-party (BSD-2):

```bash
cd ~/lulugang/src && git clone https://github.com/Slamtec/sllidar_ros2.git    # tested: v1.0.1
```

## 4. udev names for the ESP32 and the LiDAR

The ESP32 and the RPLidar both use a CP2102 USB-serial chip with the **same serial number**. They are told apart by the **physical USB port**:

| Name | Device | USB port |
|---|---|---|
| `/dev/lulu_base` | ESP32 | 1.2 |
| `/dev/lulu_lidar` | RPLidar | 1.4 |

```bash
sudo cp ~/lulugang/udev/99-lulugang.rules /etc/udev/rules.d/
sudo udevadm control --reload && sudo udevadm trigger
ls -l /dev/lulu_base /dev/lulu_lidar
```

If you use other ports:
1. Run `udevadm info -q property -n /dev/ttyUSB0 | grep ID_PATH`.
2. Edit the rule to match.
3. Don't swap the cables afterwards.

## 5. Docker image

```bash
cd ~/lulugang/docker
sudo docker build -t lulugang:jazzy .
```

The image is based on `microros/micro-ros-agent:jazzy`. It adds robot_localization, robot_state_publisher, xacro and vision_msgs. It is about 1.4 GB.

## 6. Build the workspace (inside the container)

```bash
~/lulugang/run_robot.sh --build
```

This runs `colcon build` in the container. It skips `lulugang_gazebo` and `lulugang_navigation`, which run on the PC. After the build it starts the robot. Press `Ctrl+C` to stop.

## 7. BPU model check

The BPU model and sample code come with RDK OS. They are not in this repository.

```bash
ls /app/pydev_demo/02_detection_sample/02_ultralytics_yolo11/yolo11n_detect_bayese_640x640_nv12.bin
sha256sum /app/pydev_demo/02_detection_sample/02_ultralytics_yolo11/yolo11n_detect_bayese_640x640_nv12.bin
# 1cbe63d90aecaf094349b8ec3199a000c7041ed7a62b5aee163673d3047024c4  (same file as the RDK Model Zoo)
hrt_model_exec perf --model_file /app/pydev_demo/02_detection_sample/02_ultralytics_yolo11/yolo11n_detect_bayese_640x640_nv12.bin \
  --thread_num 1 --frame_count 200
```

If the file is missing, download it from the RDK Model Zoo:
<https://archive.d-robotics.cc/downloads/rdk_model_zoo/rdk_x5/ultralytics_YOLO/yolo11n_detect_bayese_640x640_nv12.bin>

## 8. Performance settings (done by `run_robot.sh`)

| Setting | Where | Effect |
|---|---|---|
| CPU governor `performance` | `run_robot.sh`. Reset on reboot. | BPU benchmark 54.7 → 112.7 FPS. Live YOLO latency 26–35 → 23.5 ms. |
| `yolo_bpu_server.py --max-fps 30` | `run_robot.sh` | Live YOLO 9.6 → 18.9 FPS, which is the camera limit |

## 9. Run

```bash
~/lulugang/run_robot.sh              # base + EKF + LiDAR + YOLO-BPU + telemetry
~/lulugang/run_robot.sh --no-yolo    # without camera/YOLO
~/lulugang/run_robot.sh --shell      # shell inside the container (debug)
```

Environment overrides:

| Variable | Default | Meaning |
|---|---|---|
| `BASE_PORT` | `/dev/lulu_base` | ESP32 serial port |
| `LIDAR_PORT` | `/dev/lulu_lidar` | LiDAR serial port |
| `LULUGANG_SCAN_SENSOR` | `a1` | LiDAR model. Empty means no LiDAR. |
| `CAMERA` | `/dev/video0` | Camera device |
| `CAM_HFOV` | `60` | Camera horizontal field of view, degrees |
| `CAM_X` | `0.229` | Camera x offset from `base_link`, metres |
| `CAM_Y` | `0.0` | Camera y offset from `base_link`, metres |
| `ROS_DOMAIN_ID` | `0` | Must match the PC |

Check from the PC:

```bash
ros2 topic hz /odom      # ~30 Hz
ros2 topic hz /scan      # ~5.5–10 Hz
ros2 topic echo --once /rdk/status
```
