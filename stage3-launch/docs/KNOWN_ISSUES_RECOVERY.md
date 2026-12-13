# Known issues and recovery

## Recovery cheat sheet

| Symptom | Cause | Recovery |
|---|---|---|
| `sllidar_node: Can not start scan: 80008000`, `/scan` = 0 Hz | The LiDAR is still in scan mode from the last run (restarted too fast) | `Ctrl+C`, **wait 10 s**, then run `run_robot.sh` again. If that fails, unplug and replug the LiDAR USB in the **same port** (1.4). |
| `!!! ESP32 not found at /dev/lulu_base` | Cable in the wrong USB port, or the udev rule is missing | Use port 1.2 and check `ls -l /dev/lulu_*` (see INSTALL_RDK §4) |
| `/odom` missing on the PC | The micro-ROS agent lost the ESP32 | Press the ESP32 reset button, or restart `run_robot.sh` |
| The **RDK X5** tab shows "stale" | No `/rdk/status` for 3.5 s, because the Wi-Fi link is congested | See *Wi-Fi bandwidth* below. Check with `ros2 topic hz /rdk/status` on the PC. |
| `nav_node: Nav2 ไม่พร้อมใน 45 s — กำลังเปิดใหม่` (Nav2 not ready in 45 s, restarting) | Nav2 lifecycle took too long to come up | Nothing to do: `nav_node` restarts Nav2 itself. It recovered both times this happened on 2026-12-11. |
| `nav_node` stuck at "starting" | An old Nav2 instance did not exit | Press 🛰 or 🧭 again. A stuck request times out after 3 s and is retried. |
| The robot doesn't move after a voice command | E-stop lock active, or Nav2 is driving | Press ■ STOP once more and check the `/voice/status` text on the web page |
| Phone: microphone blocked | The page is not HTTPS, or the certificate was not accepted | Open `https://<pc-ip>:8443` and accept the certificate. If the PC's IP changed, delete `~/.config/voice_control/{cert,key}.pem`. |
| `yolo_compare` cannot open the camera | `yolo_bpu_server.py` is using it | Answer **y** when `run_compare.sh` asks. Afterwards, restart `run_robot.sh`. |
| `colcon build`: `File exists: .../web_ui/assets/...` | Vite produced new file names | `rm -rf build/voice_control/web_ui install/voice_control/share/voice_control/web_ui`, then build again |
| LLM error 422 "too_long" | Chat history over the API limit | Fixed: history is capped at 36 messages |

## Known issues and limitations

1. **Wi-Fi bandwidth on a phone hotspot.** The board→PC traffic is about 6.4 Mbit/s: 10 Hz JPEG frames plus scan, TF and odom. Each packet crosses the air twice (RDK → phone → PC).
   - **Fixed (2026-12-11):** the PC `yolo_node` was pulling a second copy of the camera stream during mapping. It now stays idle while the RDK X5 publishes detections. Since the fix, the PC receives `/scan`, `/odom` and `/rdk/status` at full rate.
   - **Still open:** the web page on the phone can mark the RDK tab "stale" while mapping. The same hotspot also carries map, costmap and camera data to the phone.
   - **Workarounds:**
     - use a real router instead of a phone hotspot;
     - lower `--jpeg-fps` in `run_robot.sh`;
     - close the camera panel on the web page.
2. **Map updates slowly while mapping.** SLAM Toolbox adds a scan only after the robot moves 0.5 m or turns 0.5 rad, and it republishes the map every 5 s. Lower `minimum_travel_distance`, `minimum_travel_heading` and `map_update_interval` in `slam.yaml` for faster feedback. This costs a little more CPU on the PC.
3. **The LLM path is slow.** Typhoon chat took **7.5–12.6 s** for free-form questions on 2026-12-11, which is above the 4 s goal (G6). Core commands use the offline keyword parser and react within about 1–2 s.
4. **The LLM and Thai cloud ASR need the Internet.** Offline, only keyword commands and typed input work. The phone's browser voice replaces gTTS.
5. **Navigation depends on the PC.** Nav2 and SLAM run on the PC, so a network drop stops navigation. The robot halts safely through the 200 ms firmware watchdog.
6. **Object distance accuracy.** It is accurate (±2–3 cm) only when the object crosses the LiDAR plane. Otherwise it is a coarse size-based estimate. The Astra depth stream is not used yet.
7. **Encoder counts.** These are set to 700 for all wheels; the measured values are 665–696. Odometry scale is corrected mainly by the EKF and SLAM.
8. **EKF timing.** `robot_localization` sometimes logs "Failed to meet update rate". This happened less often after the CPU governor was set to `performance`.
9. **CPU governor `performance`.** This keeps the RDK X5 CPU at 1.5 GHz, which makes it about 2 °C warmer: 68–70 °C during the demo. Keep the SoC below 75 °C, and add airflow if it runs hotter.
10. **Camera–LiDAR timing.** Each detection is paired with the latest scan, which can be up to about 180 ms off. The detection is stamped when it reaches ROS, not when the camera captured it. While the robot turns quickly (about 1 rad/s), an object's bearing can be off by up to about 10°, so its distance may come from a neighbouring LiDAR point. Driving straight, the effect is ≤ 4.5 cm. Details: [ARCHITECTURE.md §4](ARCHITECTURE.md#4-multi-sensor-timing-and-fusion).
11. **English and Chinese ASR** (Whisper-small on the CPU) take about 4–5 s per sentence. Thai (Typhoon) is faster.
