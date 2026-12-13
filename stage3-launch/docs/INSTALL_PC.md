# Install — host PC

The host PC runs the voice/web stack, Nav2 and SLAM Toolbox. Tested setup:
- Ubuntu 24.04.4, ROS 2 Jazzy
- Intel laptop with **no NVIDIA GPU**, so everything runs on the CPU
- Node 18.19 / npm 9.2

## 1. ROS 2 Jazzy and packages

Install ROS 2 Jazzy Desktop first: <https://docs.ros.org/en/jazzy/Installation/Ubuntu-Install-Debs.html>.

Then install the extra packages:

```bash
sudo apt install -y \
  ros-jazzy-navigation2 ros-jazzy-nav2-bringup ros-jazzy-slam-toolbox \
  ros-jazzy-robot-localization ros-jazzy-twist-mux \
  ros-jazzy-rosbridge-server ros-jazzy-rosapi \
  ros-jazzy-v4l2-camera ros-jazzy-compressed-image-transport ros-jazzy-vision-msgs \
  ros-jazzy-xacro ros-jazzy-robot-state-publisher ros-jazzy-joint-state-publisher \
  ros-jazzy-ros-gz-sim ros-jazzy-ros-gz-bridge \
  python3-colcon-common-extensions python3-venv python3-opencv \
  openssl nodejs npm git
```

The Gazebo packages are only needed for `lulugang_gazebo`.

Versions tested:

| Package | Version |
|---|---|
| nav2-bringup | 1.3.12 |
| slam-toolbox | 2.8.5 |
| robot-localization | 3.8.3 |
| twist-mux | 4.5.0 |
| rosbridge-server | 2.7.0 |
| v4l2-camera | 0.7.1 |
| vision-msgs | 4.1.1 |

> **PATH gotcha.** If PlatformIO is installed, `~/.platformio/penv/bin` may come before the system Python in `PATH`. Always call `/usr/bin/python3` and `/usr/bin/colcon` with the full path.

## 2. Network and ROS domain

The PC and the RDK X5 must be on the same Wi-Fi network and use the same `ROS_DOMAIN_ID`. The default is 0.

Add these lines to `~/.bashrc` on the PC:

```bash
source /opt/ros/jazzy/setup.bash
export ROS_DOMAIN_ID=0
export ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET
export RMW_IMPLEMENTATION=rmw_fastrtps_cpp
```

## 3. Copy the workspaces

The code expects `~/banhrdk` and `~/lulugang`. Several paths point there, for example `robot_xacro` and `sim/`.

```bash
git clone https://github.com/banh0001/RDK-Dream-Keeper-Winter-2026-APILUCK-NOPPKUN.git ~/rdk-dream-keeper
cp -r ~/rdk-dream-keeper/stage3-launch/banhrdk  ~/banhrdk
cp -r ~/rdk-dream-keeper/stage3-launch/lulugang ~/lulugang
```

## 4. Python venv (ASR, TTS, YOLO fallback, web server)

```bash
cd ~/banhrdk
/usr/bin/python3 -m venv --system-site-packages .venv   # --system-site-packages: rclpy must stay visible
touch .venv/COLCON_IGNORE
.venv/bin/pip install --extra-index-url https://download.pytorch.org/whl/cpu \
    -r src/voice_control/requirements-lock.txt          # exact tested versions
# or: -r src/voice_control/requirements.txt             # minimum versions
```

You don't need to activate the venv. The launch file adds `~/banhrdk/.venv` to `PYTHONPATH` itself (`venv:=` argument).

Models download on first use, into `~/.cache/huggingface` and `~/.cache/voice_control`:

| Model | Used for |
|---|---|
| `typhoon-ai/typhoon-asr-realtime` | Thai ASR |
| `openai/whisper-small` | EN/ZH ASR, int8 on the CPU |
| `facebook/mms-tts-tha` | Offline Thai voice. gTTS is used when online. |
| `yolo11n.pt` | Ultralytics CPU fallback. Only used when no RDK X5 is publishing detections. |

## 5. Build the web UI and the workspaces

```bash
cd ~/banhrdk/src/voice_control/web_ui
npm ci            # three 0.170.0, roslib 1.4.1, vite 5.4.11 (from package-lock.json)
npm run build     # -> web_ui/dist, installed by colcon

source /opt/ros/jazzy/setup.bash
cd ~/lulugang && /usr/bin/colcon build --symlink-install --packages-skip yolo_compare
cd ~/banhrdk  && /usr/bin/colcon build --symlink-install
```

Add the workspaces to `~/.bashrc`:

```bash
source ~/lulugang/install/setup.bash
source ~/banhrdk/install/setup.bash
```

## 6. API keys (optional, for cloud ASR and the LLM agent)

Keys are read from files outside the repository, or from environment variables:

```bash
mkdir -p ~/.config/voice_control && chmod 700 ~/.config/voice_control
echo "<your Typhoon key>"   > ~/.config/voice_control/typhoon_api_key     # https://playground.opentyphoon.ai/api-key
echo "<your Anthropic key>" > ~/.config/voice_control/anthropic_api_key   # only if chat_engine: claude
chmod 600 ~/.config/voice_control/*_api_key
```

Without a key, the offline Thai keyword parser still handles every core command (move, stop, map, places, objects). Free-form chat is the only thing that stops working.

## 7. HTTPS for the phone microphone

The browser only allows the microphone over HTTPS. On first start, `web_server` creates a self-signed certificate with the PC's IP in the SAN. The files are `~/.config/voice_control/{cert,key}.pem`.

If the PC's IP changes, delete both files and restart. The phone will ask you to accept the certificate once.

For a trusted certificate, use `mkcert`. See `banhrdk/src/voice_control/README.md` §2.

## 8. Check

```bash
cd ~/banhrdk && .venv/bin/python -m pytest -q src/voice_control/test     # 313 tests pass
~/banhrdk/sim/sim_nav.sh                                                # full stack in the 2D simulator
```

In the simulator, open `https://<pc-ip>:8443` and say or type "สร้างแผนที่" (build a map).

## 9. Optional: the `yolo_compare` benchmark app

`yolo_compare` runs on the RDK X5 and is deployed from the PC. The CPU path needs an ONNX model, which is not committed (AGPL-3.0). Export it before deploying:

```bash
cd ~/lulugang/src/yolo_compare
mkdir -p models
~/banhrdk/.venv/bin/yolo export model=yolo11n.pt format=onnx imgsz=640 opset=12
mv yolo11n.onnx models/
./deploy_to_rdk.sh sunrise@<rdk-ip>       # rsync --delete: export the model first
```

See [`lulugang/src/yolo_compare/README.md`](../lulugang/src/yolo_compare/README.md).
