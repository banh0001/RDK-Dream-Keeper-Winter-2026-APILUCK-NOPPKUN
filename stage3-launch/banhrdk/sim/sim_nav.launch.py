# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""โลกจำลอง + voice_control ครบชุด (ไม่ต้องมีหุ่นจริง) — เรียกผ่าน ~/banhrdk/sim/sim_nav.sh"""
import os
import shlex

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess, IncludeLaunchDescription, TimerAction
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from ament_index_python.packages import get_package_share_directory

HERE = os.path.dirname(os.path.abspath(__file__))


def generate_launch_description():
    desc = os.path.join(get_package_share_directory('lulugang_description'), 'launch', 'description.launch.py')
    vc = os.path.join(get_package_share_directory('voice_control'), 'launch', 'voice_control.launch.py')
    world_args = os.environ.get('SIM_WORLD_ARGS', '')     # ตั้งจาก sim_nav.sh
    return LaunchDescription([
        DeclareLaunchArgument('params_file'),
        DeclareLaunchArgument('start_asr', default_value='true'),
        DeclareLaunchArgument('start_tts', default_value='true'),
        DeclareLaunchArgument('rosbridge_port', default_value='9091'),
        # URDF ตัวจริงของ lulugang -> TF base_footprint -> base_link -> laser ...
        IncludeLaunchDescription(PythonLaunchDescriptionSource(desc),
                                 launch_arguments={'publish_joints': 'true', 'rviz': 'false'}.items()),
        # แทนบอร์ด: /scan, /odom, TF odom->base_footprint จาก /cmd_vel
        ExecuteProcess(cmd=['/usr/bin/python3', os.path.join(HERE, 'sim_world.py'), *shlex.split(world_args)],
                       output='screen', name='sim_world'),
        TimerAction(period=2.0, actions=[IncludeLaunchDescription(
            PythonLaunchDescriptionSource(vc),
            launch_arguments={'params_file': LaunchConfiguration('params_file'),
                              'rosbridge_port': LaunchConfiguration('rosbridge_port'),
                              'start_camera': 'false', 'start_yolo': 'false',
                              'start_asr': LaunchConfiguration('start_asr'),
                              'start_tts': LaunchConfiguration('start_tts')}.items())]),
    ])
