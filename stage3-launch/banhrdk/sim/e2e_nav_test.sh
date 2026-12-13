#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
# ทดสอบทั้งลูปอัตโนมัติ (เปิด ~/banhrdk/sim/sim_nav.sh ไว้ใน terminal อื่นก่อน)
export ROS_DOMAIN_ID=${SIM_DOMAIN:-77}
set +u; source /opt/ros/jazzy/setup.bash
exec /usr/bin/python3 "$(dirname "$(readlink -f "$0")")/e2e_nav_test.py" "$@"
