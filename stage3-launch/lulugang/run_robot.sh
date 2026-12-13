#!/bin/bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
# =====================================================================
#  LULU robot bringup on RDK X5  (ROS 2 Jazzy in Docker)
#
#    ~/lulugang/run_robot.sh              bringup + YOLO-BPU + camera
#    ~/lulugang/run_robot.sh --no-yolo    bringup only
#    ~/lulugang/run_robot.sh --build      rebuild workspace first (after editing src/)
#    ~/lulugang/run_robot.sh --shell      open a shell in the container
#
#  starts: micro_ros_agent (ESP32), EKF, robot_state_publisher, sllidar,
#          YOLO11n on BPU (host) + relay -> /yolo/detections, /image_raw/compressed
#          rdk_monitor -> /rdk/status (CPU/BPU/temp/YOLO fps/topic Hz, shown on the web)
#  Ctrl+C stops everything.
# =====================================================================
set -e
WS=$HOME/lulugang
IMAGE=lulugang:jazzy
NAME=lulugang
BASE_PORT=${BASE_PORT:-/dev/lulu_base}     # ESP32   (udev: USB port 1.2)
LIDAR_PORT=${LIDAR_PORT:-/dev/lulu_lidar}  # RPLidar (udev: USB port 1.4)
LIDAR=${LULUGANG_SCAN_SENSOR:-a1}          # RPLidar A1 (115200). "" = no lidar
CAMERA=${CAMERA:-/dev/video0}              # Astra Pro RGB (UVC)

YOLO=1; BUILD=0; SHELL_ONLY=0
for a in "$@"; do
  case $a in
    --no-yolo) YOLO=0 ;;
    --build)   BUILD=1 ;;
    --shell)   SHELL_ONLY=1 ;;
    -h|--help) sed -n 4,16p "$0"; exit 0 ;;
    *) echo "unknown option $a"; exit 1 ;;
  esac
done

DOCKER="sudo docker run --rm --net=host --ipc=host --privileged -v /dev:/dev -v $WS:/lulugang \
  -e ROS_DOMAIN_ID=${ROS_DOMAIN_ID:-0} -e LULUGANG_SCAN_SENSOR=$LIDAR"

# the standalone agent would fight over the ESP32 serial port
sudo docker rm -f microros_agent $NAME >/dev/null 2>&1 || true

# CPU at full speed (1.5 GHz) the whole time: YOLO11n on the BPU 54.7 -> 112.7 FPS (hrt_model_exec perf, 1 thread)
# because the model's CPU-side ops no longer wait for schedutil to ramp up. Reset by a reboot.
echo performance | sudo tee /sys/devices/system/cpu/cpufreq/policy0/scaling_governor >/dev/null \
  && echo ">>> CPU governor: performance"

if [ $SHELL_ONLY = 1 ]; then exec $DOCKER -it --name ${NAME}_shell $IMAGE bash; fi

if [ $BUILD = 1 ] || [ ! -f $WS/install/setup.bash ]; then
  echo ">>> colcon build (inside container)"
  $DOCKER $IMAGE bash -c "cd /lulugang && colcon build --symlink-install \
      --packages-skip lulugang_gazebo lulugang_navigation"
fi

[ -e "$BASE_PORT" ] || { echo "!!! ESP32 not found at $BASE_PORT"; exit 1; }
if [ -n "$LIDAR" ] && [ ! -e "$LIDAR_PORT" ]; then
  echo "!!! lidar not found at $LIDAR_PORT -> starting without lidar"; LIDAR=""
fi

YOLO_PID=""
cleanup() {
  [ -n "$YOLO_PID" ] && kill $YOLO_PID 2>/dev/null
  sudo docker rm -f $NAME >/dev/null 2>&1 || true
}
trap cleanup EXIT INT TERM

RELAY=""
if [ $YOLO = 1 ]; then
  if [ -e "$CAMERA" ]; then
    python3 $WS/yolo_bpu/yolo_bpu_server.py --device $CAMERA --max-fps 30 > /tmp/yolo_bpu.log 2>&1 &
    YOLO_PID=$!
    RELAY="python3 /lulugang/yolo_bpu/yolo_relay.py --ros-args -p camera_hfov_deg:=${CAM_HFOV:-60} -p camera_x:=${CAM_X:-0.229} -p camera_y:=${CAM_Y:-0.0} & "
    echo ">>> YOLO-BPU started (log: /tmp/yolo_bpu.log)"
  else
    echo "!!! camera $CAMERA not found -> starting without YOLO"
  fi
fi

echo ">>> bringup  base=$BASE_PORT  lidar=${LIDAR:-none} $LIDAR_PORT"
$DOCKER -t --name $NAME -e LULUGANG_SCAN_SENSOR=$LIDAR $IMAGE bash -c "$RELAY python3 /lulugang/yolo_bpu/rdk_monitor.py & \
  ros2 launch lulugang_bringup bringup.launch.py base_serial_port:=$BASE_PORT \
  lidar_serial_port:=$LIDAR_PORT"
