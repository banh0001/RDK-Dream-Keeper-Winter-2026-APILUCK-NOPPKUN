#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
# พิมพ์แทนพูด: ~/banhrdk/sim/say.sh "ตรงนี้คือโต๊ะ"   (-w 60 = รอจนถึงเป้าหมาย)
export ROS_DOMAIN_ID=${SIM_DOMAIN:-77}
set +u; source /opt/ros/jazzy/setup.bash
exec /usr/bin/python3 "$(dirname "$(readlink -f "$0")")/say.py" "$@"
