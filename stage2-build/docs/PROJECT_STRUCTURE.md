# LULUGANG MECANUM — Project Structure & Conventions (Challenge 3)

| Field | Value |
|---|---|
| Document | `docs/PROJECT_STRUCTURE.md` |
| Version | 1.1 |
| Date | 2026-12-02 |
| Repository | https://github.com/banh0001/RDK-Dream-Keeper-Winter-2026-APILUCK-NOPPKUN |

---

## 1. Folder tree (submission repository)

> In the repository these Stage 2 documents live in the `stage2-build/` folder, next to `stage1-ignite/`. The tree below is the planned layout of the robot code.

The code currently lives in three working folders: the ESP32 firmware, the `lulugang` ROS 2 workspace, and the `voice_control` package. For submission they are combined into **one repository** with the layout below. The right-hand column shows where each folder comes from today.

```text
lulugang-mecanum/
├── README.md                    # quick start: build, flash, run (robot + PC)
├── PROPOSAL.md                  # Stage 2 entry document (Challenges 1–3)
├── ROADMAP.md                   # daily milestones to the Stage 3 demo
├── LICENSE                      # MIT (own code); vendored code keeps its upstream license
├── docs/
│   ├── CONCEPT.md               # Challenge 1
│   ├── ARCHITECTURE.md          # Challenge 2
│   ├── BOM.md                   # Challenge 3
│   ├── RISKS.md                 # Challenge 3
│   ├── PROJECT_STRUCTURE.md     # Challenge 3 (this file)
│   ├── images/                  # PNG exports of every Mermaid diagram, photos, screenshots
│   └── guides/                  # setup notes (RDK X5 + micro-ROS Jazzy, troubleshooting)
├── firmware/                    # ← LUNA_BOT_CUSTOM (ESP32, PlatformIO + micro-ROS)
│   ├── platformio.ini           #   env: lulu_robot, board_microros_distro = jazzy
│   ├── src/firmware.ino
│   ├── config/lulu_robot.h      #   pins, PID gains, wheel geometry
│   ├── lib/                     #   kinematics, motor, encoder, imu, pid
│   └── scripts/upload.sh        #   build/flash with /opt/ros removed from PATH
├── src/                         # ROS 2 Jazzy packages (colcon workspace src)
│   ├── lulugang_bringup/        # ← ~/lulugang/src: agent + EKF + LiDAR + description launch
│   ├── lulugang_description/    #   URDF/xacro, meshes, RViz config
│   ├── lulugang_ekf/            #   robot_localization config
│   ├── lulugang_navigation/     #   Nav2 params, SLAM Toolbox params, maps
│   ├── lulugang_gazebo/         #   simulation (PC only)
│   ├── sllidar_ros2/            #   RPLidar driver (vendored, upstream license)
│   └── voice_control/           # ← ~/banhrdk/src/voice_control: voice, LLM agent, web UI, nav_node
│       ├── voice_control/       #     Python nodes
│       ├── launch/              #     voice_control.launch.py, nav_stack.launch.py
│       ├── config/              #     voice_control.yaml, dances.yaml, twist_mux.yaml
│       ├── web_ui/              #     TypeScript + three.js source (Vite build → dist/)
│       └── test/                #     pytest unit tests
├── rdk/                         # things that run on the RDK X5 itself
│   ├── docker/                  # ← ~/lulugang/docker: Dockerfile (lulugang:jazzy), entrypoint.sh
│   ├── run_robot.sh             # one-command bring-up on the robot
│   ├── udev/99-lulugang.rules   # /dev/lulu_base, /dev/lulu_lidar by USB port path
│   └── yolo_bpu/                # ← ~/lulugang/yolo_bpu
│       ├── yolo_bpu_server.py   #   host: camera + YOLO11n on BPU → UDP
│       ├── yolo_relay.py        #   container: UDP → ROS 2, range fusion
│       ├── object_range.py      #   camera + LiDAR distance (pure Python, unit-testable)
│       ├── rdk_monitor.py       #   /rdk/status telemetry
│       └── coco_th.py           #   COCO → Thai labels
├── models/
│   └── README.md                # which .bin to use and where to get it (binaries not committed)
├── launch/                      # top-level demo launch files (robot + PC)
│   └── demo_pc.launch.py        # voice_control + nav_node with demo parameters (planned)
├── scripts/                     # helper tools: pre-flight check, topic-rate check, benchmark logger
└── projects/
    └── ApiluckNoppkun-Project-ServiceRobotNav.md   # showcase file for the challenge PR
```

## 2. What runs where

| Folder | Built / run on | How |
|---|---|---|
| `firmware/` | Build on PC, flash to ESP32 | `firmware/scripts/upload.sh lulu_robot upload` |
| `src/lulugang_*`, `src/sllidar_ros2` | RDK X5 (Docker) and PC | `colcon build --symlink-install` (on RDK, inside `lulugang:jazzy`; skip gazebo/navigation) |
| `src/voice_control` | PC | `colcon build --packages-select voice_control`. Web UI: `npm run build` in `web_ui/` |
| `rdk/` | RDK X5 | `rdk/run_robot.sh` (starts the container and the host YOLO-BPU process) |
| `models/` | RDK X5 | BPU model referenced by `yolo_bpu_server.py` |

## 3. Conventions

### 3.1 Code and packages

| Topic | Convention |
|---|---|
| ROS 2 distro | **Jazzy** for every node. The RDK host's Humble is not used by the robot stack. |
| Package names | `lulugang_<function>` for robot packages. `voice_control` for the HRI stack. |
| Node names | `snake_case`, one responsibility per node (see the module table in ARCHITECTURE.md) |
| Topic namespaces | `/voice/*` speech + dialogue, `/nav/*` navigation, `/yolo/*` vision, `/objects/*` object memory, `/rdk/*` board telemetry, `/motor/*` firmware debug. Velocity sources are `cmd_vel_<source>`, and only twist_mux publishes `/cmd_vel`. |
| Message types | Standard ROS messages first (`Twist`, `Odometry`, `LaserScan`, `vision_msgs`). Rich, fast-changing app data goes as JSON in `std_msgs/String`, with the schema documented in the node's docstring. |
| Parameters | All tunables in YAML (`config/`) or launch arguments. No magic numbers in code. Robot geometry comes only from the URDF and `config/lulu_robot.h`. |
| Python | Python 3.12 on the PC. Pure logic in ROS-free modules (e.g. `object_range.py`, `robot_senses.py`, `keyword_parser.py`) so it can be unit-tested with `pytest`. |
| Language | Code, identifiers and docs in **English**. User-facing robot speech and UI in **Thai**. |

### 3.2 Models

- Binary models (`*.bin`, `*.onnx`, `*.pt`) are **not committed**. `models/README.md` lists the file name, source and checksum.
- BPU models use the `<model>_<task>_<platform>_<WxH>_<format>.bin` naming, e.g. `yolo11n_detect_bayese_640x640_nv12.bin`.

### 3.3 Secrets and local files

- API keys are **never** committed. The Typhoon key is read from `~/.config/voice_control/typhoon_api_key` (chmod 600).
- `.gitignore` includes: `build/`, `install/`, `log/`, `.pio/`, `node_modules/`, `web_ui/dist/`, `*.bin`, `maps/*.posegraph`, `__pycache__/`.

### 3.4 Git workflow

| Item | Convention |
|---|---|
| Branches | `main` (always demo-able), `feat/<name>`, `fix/<name>` |
| Commits | Conventional Commits: `feat:`, `fix:`, `docs:`, `test:`, `chore:` |
| Docs versioning | Every document starts with a header table with **Version** and **Date**. Bump the minor version for content changes. Log changes in the document's change/progress log. |
| Releases | Tag `stage2-v1.0` (this proposal), `stage3-demo` (demo build) |
| Tests | `pytest -q src/voice_control/test` must pass before merging to `main` |

### 3.5 Diagrams

- Mermaid inside Markdown (GitHub renders it), `base` theme, font size ≥ 14 px.
- High contrast in both GitHub light and dark mode: every node and group has a **light fill with dark navy text** (`#1F2A44`, no pure black), arrows are mid-grey (`#7A869A`), edge labels sit on white. Nothing is drawn as dark text directly on the page background.
- Colour code: blue = sensors, purple = AI / perception (RDK X5), orange = planning / host PC, green = actuators / ESP32, teal = external (PC, phone, cloud), yellow = power.
- Exported PNG/SVG copies go in `docs/images/` for the community post.

---

## Change log

| Version | Date | Change |
|---|---|---|
| 1.0 | 2026-12-01 | First version |
| 1.1 | 2026-12-02 | Repository URL, MIT license, showcase file name, diagram colour rules |
