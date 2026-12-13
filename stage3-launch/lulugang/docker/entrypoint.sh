#!/bin/bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
# source ROS 2 Jazzy + micro_ros_agent + lulugang workspace (mounted at /lulugang)
source /opt/ros/jazzy/setup.bash
source /uros_ws/install/local_setup.bash
[ -f /lulugang/install/local_setup.bash ] && source /lulugang/install/local_setup.bash
# same Fast DDS profile as the micro-ROS image (no shared memory across container boundary)
export FASTRTPS_DEFAULT_PROFILES_FILE=/tmp/disable_fastdds_shm.xml
exec "$@"
