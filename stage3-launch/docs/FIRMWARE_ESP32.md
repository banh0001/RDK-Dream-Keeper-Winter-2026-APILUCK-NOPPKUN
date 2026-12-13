# ESP32 firmware (micro-ROS base controller)

The firmware is adapted from linorobot2_hardware (Apache-2.0). It runs on an **ESP32 DevKit** (PlatformIO env `lulu_robot`).

What it does:

| Function | Detail |
|---|---|
| Wheel control | Mecanum inverse kinematics and **4× wheel PID at 50 Hz** |
| Odometry | `/odom/unfiltered` from the wheel encoders |
| IMU | `/imu/data` from the MPU6050 (I²C, SDA 21 / SCL 22) |
| Velocity input | Subscribes to `/cmd_vel` (`geometry_msgs/Twist`) |
| Debug | Publishes `/motor/rpm` and `/motor/ticks` |
| Watchdog | **Stops all wheels if no `/cmd_vel` arrives for 200 ms** |
| Link | micro-ROS over USB serial at **921600 baud**. Node name `lulu_robot_base_node`. |

## 1. Install PlatformIO

```bash
curl -fsSL -o get-platformio.py https://raw.githubusercontent.com/platformio/platformio-core-installer/master/get-platformio.py
python3 get-platformio.py
sudo curl -fsSL https://raw.githubusercontent.com/platformio/platformio-core/develop/platformio/assets/system/99-platformio-udev.rules \
  -o /etc/udev/rules.d/99-platformio-udev.rules && sudo udevadm control --reload
```

VS Code with the PlatformIO extension also works. Open the `firmware/main` folder.

Pinned versions in `platformio.ini`:
- `espressif32@7.0.1`
- micro_ros_platformio, distro `jazzy`
- ESP32Encoder ^0.10.1
- ESP32Servo ^0.13.0
- I2Cdevlib-Core

## 2. Configure

The robot parameters are in [`firmware/config/lulu_robot.h`](../firmware/config/lulu_robot.h):

| Parameter | Value | Note |
|---|---|---|
| `MOTOR_MAX_RPM` × `MAX_RPM_RATIO` | 60 × 0.8 | Speed cap ≈ **0.25 m/s** with 100 mm wheels |
| `COUNTS_PER_REV1..4` | 700 | Measured 665–696. See [CALIBRATION.md](CALIBRATION.md). |
| `WHEEL_DIAMETER` | 0.100 m | |
| `LR_WHEELS_DISTANCE` | 0.58 m | |
| `K_P` / `K_I` / `K_D` | 1.01 / 2.17 / 0.2 | Same for all 4 wheels |
| Motor driver | Cytron MD10C | PWM = speed, IN_A = direction. 8-bit PWM at 8 kHz. |
| Pins | see the file | Encoders: 4/16, 14/15, 17/5, 18/19. PWM/DIR: 13/12, 23/27, 26/25, 33/32. |

## 3. Build and flash

Connect the ESP32 to the PC by USB. It shows up as `/dev/ttyUSB0`. Then:

```bash
cd stage3-launch/firmware/main
pio run -e lulu_robot                 # build (the first build downloads micro-ROS, ~10 min)
pio run -e lulu_robot -t upload       # flash
```

After flashing, plug the ESP32 into **USB port 1.2** of the RDK X5. That port becomes `/dev/lulu_base` (see [INSTALL_RDK.md](INSTALL_RDK.md) §4).

## 4. Check

```bash
~/lulugang/run_robot.sh --no-yolo     # on the RDK X5
ros2 topic hz /odom/unfiltered        # on the PC: ~40 Hz
ros2 topic hz /imu/data               # ~40 Hz
```

**Lift the wheels off the ground first**, then send a test command:

```bash
ros2 topic pub -r 10 /cmd_vel geometry_msgs/Twist "{linear: {x: 0.1}}"
```

All four wheels should turn forward. Stop with `Ctrl+C`. The wheels must stop within 200 ms (watchdog).
