# Calibration

Do these steps in order after you assemble the robot, or after you move any sensor. **Lift the wheels** for steps 1–2.

## 1. Encoder counts per revolution (firmware)

1. Mark one wheel. Run `ros2 topic echo /motor/ticks` and turn the wheel by hand exactly 10 turns.
2. Calculate `COUNTS_PER_REVn = ticks / 10`.
3. Measured on LULU: 665 / 669 / 670 / 696. The firmware currently uses **700 for all four wheels**.
4. Edit `firmware/config/lulu_robot.h` and re-flash.

Check the direction too. Send `linear.x = 0.1`. All four `/motor/rpm` values must be positive. If one wheel is wrong, flip its `MOTORn_INV` or `MOTORn_ENCODER_INV`.

## 2. Wheel PID

The defaults are `K_P 1.01 / K_I 2.17 / K_D 0.2`, the same on every wheel.

1. Send a step command, for example `linear.x = 0.15`.
2. Plot `/motor/rpm` in the web analyzer (`/analyzer`) or in PlotJuggler.
3. Target: reach the set point within about 0.3 s with less than 10 % overshoot.

## 3. Odometry scale

1. Put the robot on the floor and mark its start position with tape.
2. Say "เดินหน้า 2 เมตร" (forward 2 metres) and measure the real distance.
3. If the error is more than 3 %, adjust `WHEEL_DIAMETER`.
4. Repeat for rotation: say "หมุน 360 องศา" (turn 360 degrees). If the rotation is off, adjust `LR_WHEELS_DISTANCE`.
5. The EKF (`lulugang/src/lulugang_ekf/config/ekf.yaml`) fuses the IMU yaw rate, so small rotation errors are corrected.

## 4. LiDAR mounting

The LiDAR pose is set in `lulugang/src/lulugang_description/urdf/lulugang_properties.urdf.xacro` (`lulugang_lidar_x/y/z`, `rpy`).

To check it:
1. Open RViz or the web 3D view and stand in front of the robot.
2. The scan points must appear **in front of** `base_link`.
3. If they appear behind it, the yaw is off by π. LULU's yaw was fixed on 2026-12-01.

## 5. Camera position and field of view (object distance)

`yolo_relay` matches each YOLO box with the LiDAR points inside the same bearing range. This needs two settings in `run_robot.sh`:

| Variable | Default | Meaning |
|---|---|---|
| `CAM_X` | 0.229 m | Camera position from `base_link`, forward |
| `CAM_Y` | 0.0 m | Camera position from `base_link`, sideways |
| `CAM_HFOV` | 60° | Horizontal field of view of the Astra Pro RGB stream at 640×480 |

How to check:
1. Put a person or a box at 0.5 / 1 / 2 / 3 m in front of the robot, measured with a tape measure.
2. Say "เห็นอะไรบ้าง" (what do you see), or read `dist` in `/yolo/detections`.
3. Target: at most 10 cm mean error (goal G3).
4. If the bearing is off, so that objects at the image edge pick up the wrong LiDAR points, tune `CAM_HFOV`.

Objects that are not in the LiDAR plane fall back to a size-based estimate from `SIZE_PRIOR` in `yolo_bpu/object_range.py`. Examples are a bottle on a table or a TV on a wall. This estimate is coarse, about ±20–30 %. The answer says which source was used (`dist_src`).

## 6. Navigation

These settings are in `lulugang/src/lulugang_navigation/config/nav2_params.yaml`.

| Parameter | Value | Note |
|---|---|---|
| Footprint radius | 0.22 m | |
| MPPI `vx_max` / `vy_max` | 0.25 m/s | Matches the firmware cap |
| MPPI `wz_max` | 1.9 rad/s | |
| `xy_goal_tolerance` | **0.15 m** | Changed from 0.25 on 2026-12-09 for more precise arrival |

SLAM settings are in `slam.yaml`:
- `resolution` 0.05 m
- `map_update_interval` 5 s
- `minimum_travel_distance` 0.5 m

Lower these values if the map should update faster while mapping (see KNOWN_ISSUES).
