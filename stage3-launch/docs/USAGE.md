# Usage

## 0. Start and stop

| Step | Where | Command |
|---|---|---|
| 1 | RDK X5 | `~/lulugang/run_robot.sh` |
| 2 | PC | `ros2 launch voice_control voice_control.launch.py` |
| 3 | Phone | Open `https://<pc-ip>:8443` and accept the certificate once |
| Stop | | **■ หยุด** button or say "หยุด", then `Ctrl+C` on the PC, then `Ctrl+C` on the RDK X5 |

Useful launch arguments on the PC:

| Argument | Default | Meaning |
|---|---|---|
| `use_llm` | `true` | `false` means keyword commands only (no Internet needed) |
| `asr_engine` | `typhoon_realtime` | `whisper` uses Whisper as the main Thai ASR |
| `start_tts` | `true` | `false` makes the phone speak with its own browser voice |
| `start_camera` | `true` | Starts `v4l2_camera` on the PC. It idles when no camera is attached. |
| `start_yolo` | `true` | Starts the PC `yolo_node`. It stays idle while the RDK X5 publishes `/yolo/detections`. |
| `start_nav` | `true` | Starts `nav_node`, which manages SLAM/Nav2 |
| `use_twist_mux` | `true` | Merges all velocity sources into `/cmd_vel` |

## 1. Web page

The top bar shows the LiDAR, RDK and YOLO status chips. The **■ หยุด** (stop) button is always visible.

| Tab | What it does |
|---|---|
| 🎤 **สั่งด้วยเสียง** (voice) | Hold the mic button and speak. You can also type in the text box or use the shortcut buttons. The language picker sets the language: **ไทย / EN / 中文**. The live camera view has YOLO boxes and distances, and there is a 3D robot view. |
| 🗺 **แผนที่ · นำทาง** (map/navigation) | **🛰 สร้างแผนที่** starts SLAM. **🧭 นำทาง** navigates on a saved map. **💾 บันทึกแผนที่** saves the map. **บันทึกตำแหน่งหุ่น** marks a place. Click or drag on the map to set the robot pose or a goal. The cancel button cancels the goal. |
| 🧠 **RDK X5** | Live board telemetry from `/rdk/status`: CPU per core, RAM, temperature, YOLO FPS and latency, topic rates. The tab shows "stale" if there is no update for 3.5 s. |
| `/analyzer` | Data analyzer. Record a rosbag, plot any field, and export CSV/MAT. |

## 2. Voice commands

There are two ways a command is understood:
1. **Keyword parser:** offline, about 1–2 s after you finish speaking.
2. **LLM agent:** Typhoon. Needs a key and the Internet; takes about 2–12 s. It handles free-form sentences.

The table shows the Thai command. English and Chinese commands are in [`banhrdk/src/voice_control/README_MULTILANG.md`](../banhrdk/src/voice_control/README_MULTILANG.md).

| Group | Example (Thai) | English | Result |
|---|---|---|---|
| **Stop** | หยุด · เบรก · ยกเลิก | Stop | Stops at once and skips the LLM |
| Move | เดินหน้า 1 เมตร · ถอยหลังครึ่งเมตร | Move forward one meter | Drives straight |
| Strafe | สไลด์ซ้าย 50 ซม. · ไปทางขวาสองเมตร | Slide left | Drives sideways (mecanum) |
| Diagonal | เฉียงขวาไปข้างหน้า 1 เมตร | — | Drives diagonally |
| Rotate | หมุนขวา 90 องศา · หันหลัง · หมุนรอบตัว | Turn right ninety degrees | Turns in place |
| Speed | …ช้าๆ · …เร็วๆ | — | Changes the speed |
| Dance | เต้น · เต้นวงกลม | — | Plays a dance from `config/dances.yaml` |
| **See** | เห็นอะไรบ้าง · ข้างหน้ามีอะไร | What do you see? | Lists YOLO objects with distances |
| **Find / go to object** | ไปหาเก้าอี้ · ตามหาขวดน้ำ | Find the bottle | Goes to an object seen by YOLO and remembered on the map. If the object isn't known yet, the robot turns and searches. |
| Follow | ตามฉันมา · เดินตาม | Follow me | Follows a person (YOLO + LiDAR) |
| Map | สร้างแผนที่ · บันทึกแผนที่ชื่อ บ้าน | Start mapping · Save the map as house | SLAM start / save |
| Places | ตรงนี้คือโต๊ะ · มีจุดอะไรบ้าง · ไปโต๊ะ | This is the table · Go to the table | Marks a place, lists places, or navigates to a place |
| Confirm | ใช่ / ไม่ | Yes / No | Answers the robot's question when a name is unclear |

Numbers can be Thai words (หนึ่งร้อยแปดสิบ), Thai digits (๙๐) or Arabic digits.

"ซ้าย/ขวา" (left/right) alone means **slide**. To turn, say "หมุนซ้าย" or "เลี้ยวซ้าย" (turn left).

If a place name is unclear, or several names are similar, the robot **asks before it drives**. It never guesses.

## 3. Build a map and navigate

1. **Map.** Say "สร้างแผนที่" (start mapping) or press 🛰. Drive slowly around the room by voice or by joystick.
   - The map grows on the web page.
   - YOLO objects seen while mapping are stored in `~/maps/<map>.objects.json`.
2. **Mark places (optional).** Drive to a spot and say "ตรงนี้คือโต๊ะ" (this is the table). Places are saved in `~/maps/<map>.waypoints.json`.
3. **Save.** Say "บันทึกแผนที่ชื่อ demo" (save the map as demo) or press 💾. The map is saved in `~/maps/demo.{yaml,pgm}`.
4. **Navigate.** Press 🧭 นำทาง and set the robot pose on the map if needed. Then:
   - say "ไปโต๊ะ" (go to the table) to go to a place, or
   - say "ไปหาเก้าอี้" (go to the chair) to go to an object.
5. **Interrupt.** Say "หยุด" (stop), press ■, or take over with any manual command. Nav2 has the lowest priority in `twist_mux`.

## 4. Languages

Press **ไทย / EN / 中文** on the page. The choice is saved, and the robot answers in the same language.

| Language | Speech recognition | Response time |
|---|---|---|
| Thai | Typhoon ASR | Fast |
| English / Chinese | Whisper-small | About 4–5 s per sentence on the CPU |

Details and pronunciation guides: [README_MULTILANG.md](../banhrdk/src/voice_control/README_MULTILANG.md).

## 5. Simulator (no robot)

```bash
~/banhrdk/sim/sim_nav.sh                           # 8×6 m house, full voice + SLAM + Nav2 stack
~/banhrdk/sim/sim_nav.sh --no-asr                  # type instead of speak
~/banhrdk/sim/say.sh "สร้างแผนที่"                   # send a sentence from the terminal
~/banhrdk/sim/e2e_nav_test.sh [--lang en|zh]       # automatic map → mark → go-to test
```

To run a second simulator without disturbing one that is already running:

```bash
SIM_DOMAIN=78 SIM_WEB_PORT=8445 SIM_ROSBRIDGE_PORT=9092 SIM_MAPS=~/maps_sim78 ~/banhrdk/sim/sim_nav.sh
```

See [banhrdk/sim/README.md](../banhrdk/sim/README.md).

## 6. BPU vs CPU benchmark (`yolo_compare`)

```bash
ssh sunrise@<rdk-ip>
~/yolo_compare/run_compare.sh       # answer y to pause the robot's YOLO (the camera can only be opened once)
```

1. Open `http://<rdk-ip>:8090` and press **Bench**.
2. The app runs BPU only, then CPU only, then both.
3. Download the results from `/api/bench.csv` and `/api/report.json`.
4. Afterwards, restart `run_robot.sh`.

## 7. Raw BPU benchmark

```bash
hrt_model_exec perf --model_file /app/pydev_demo/02_detection_sample/02_ultralytics_yolo11/yolo11n_detect_bayese_640x640_nv12.bin \
  --thread_num 1 --frame_count 200      # then --thread_num 2
```

Results: [RESULTS.md](RESULTS.md).

## 8. Tests

```bash
cd ~/banhrdk && .venv/bin/python -m pytest -q src/voice_control/test    # 313 unit tests
```
