#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
# ทดสอบนำทาง + คำสั่งเสียง ในโลกจำลอง (ไม่ต้องมีหุ่นจริง)
#
#   ~/banhrdk/sim/sim_nav.sh                  # บ้านจำลอง 8x6 m
#   ~/banhrdk/sim/sim_nav.sh --map ~/maps/mymap.yaml --start 0 0 0
#   ~/banhrdk/sim/sim_nav.sh --no-asr         # ไม่โหลดโมเดลฟังเสียง (สั่งด้วยการพิมพ์ / say.py เท่านั้น)
#
# แยกจากหุ่นจริงทั้งหมด: ROS_DOMAIN_ID=77, เว็บ https://<IP>:8444, rosbridge 9091, แผนที่เก็บที่ ~/maps_sim
# หุ่นจริง/voice_control ตัวจริง (domain 0, :8443) เปิดค้างไว้พร้อมกันได้
# เปิด sim ชุดที่สองพร้อมกัน ต้องเปลี่ยนทั้งหมด เช่น
#   SIM_DOMAIN=78 SIM_WEB_PORT=8445 SIM_ROSBRIDGE_PORT=9092 SIM_MAPS=~/maps_sim78 ~/banhrdk/sim/sim_nav.sh
set -e
HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
export ROS_DOMAIN_ID=${SIM_DOMAIN:-77}
WEB_PORT=${SIM_WEB_PORT:-8444}
RB_PORT=${SIM_ROSBRIDGE_PORT:-9091}
MAPS=${SIM_MAPS:-$HOME/maps_sim}
export PATH="/usr/bin:$PATH"                     # กัน python/colcon ของ PlatformIO
set +u
source /opt/ros/jazzy/setup.bash
source ~/lulugang/install/setup.bash
source ~/banhrdk/install/setup.bash
set -u

ASR=true; TTS=true; WORLD=()
while [ $# -gt 0 ]; do
  case "$1" in
    --no-asr) ASR=false ;;
    --no-tts) TTS=false ;;
    -h|--help) sed -n 4,12p "$0"; /usr/bin/python3 "$HERE/sim_world.py" --help | sed -n '/^options/,$p'; exit 0 ;;
    *) WORLD+=("$1") ;;
  esac
  shift
done

# พารามิเตอร์ = ของจริงทุกอย่าง ยกเว้นพอร์ตเว็บและโฟลเดอร์แผนที่
SRC=$(ros2 pkg prefix voice_control)/share/voice_control/config/voice_control.yaml
PARAMS="$HERE/.voice_control_sim_${ROS_DOMAIN_ID}.yaml"
sed -e "s/^\(    port: \)8443/\1$WEB_PORT/" \
    -e "s|^\(    maps_dir: \)\"~/maps\"|\1\"$MAPS\"|" \
    -e 's|^\(    seed_map: \)""|\1"none"|' "$SRC" > "$PARAMS"
# ภาษาที่เลือกใน sim ไม่ไปเปลี่ยนภาษาของหุ่นจริง
printf '    language_file: "~/.cache/voice_control/language_sim%s"\n' "$ROS_DOMAIN_ID" > "$PARAMS.lang"
/usr/bin/python3 - "$PARAMS" "$PARAMS.lang" <<'PY'
import sys
p, extra = sys.argv[1], open(sys.argv[2]).read()
lines = open(p).read().split('\n')
i = lines.index('web_server:') + 2            # web_server:\n  ros__parameters:
lines.insert(i, extra.rstrip('\n'))
open(p, 'w').write('\n'.join(lines))
PY
rm -f "$PARAMS.lang"
grep -q "    port: $WEB_PORT" "$PARAMS" && grep -q "$MAPS" "$PARAMS" || { echo "สร้าง $PARAMS ไม่สำเร็จ"; exit 1; }
if ss -ltn 2>/dev/null | grep -q ":$WEB_PORT "; then
  echo "พอร์ต $WEB_PORT ถูกใช้อยู่ (มี sim เปิดค้างอยู่แล้ว?) — ปิดตัวเดิมก่อน หรือใช้ SIM_WEB_PORT/SIM_DOMAIN อื่น"; exit 1
fi
mkdir -p "$MAPS"

IP=$(hostname -I | awk '{print $1}')
echo "================================================================"
echo " โลกจำลอง: ROS_DOMAIN_ID=$ROS_DOMAIN_ID  เว็บ: https://$IP:$WEB_PORT  แผนที่: $MAPS"
echo " สั่งด้วยการพิมพ์ (อีก terminal):  ~/banhrdk/sim/say.sh \"ไปหาโต๊ะ\""
echo " ทดสอบอัตโนมัติทั้งลูป:           ~/banhrdk/sim/e2e_nav_test.sh"
echo "================================================================"
export SIM_WORLD_ARGS="${WORLD[*]:-}"
exec ros2 launch "$HERE/sim_nav.launch.py" params_file:="$PARAMS" start_asr:=$ASR start_tts:=$TTS \
  rosbridge_port:=$RB_PORT
