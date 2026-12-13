# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""SLAM / Nav2 สำหรับหน้าเว็บ (nav_node เป็นคนรันไฟล์นี้ — ปกติไม่ต้องรันเอง)

ros2 launch voice_control nav_stack.launch.py mode:=slam                    # สร้างแผนที่ + เดินไปจุดที่คลิกได้
ros2 launch voice_control nav_stack.launch.py mode:=nav map:=~/maps/a.yaml  # map_server + AMCL + Nav2

ต่างจาก lulugang_navigation/{slam,navigation}.launch.py ตรงที่:
  - ทางออกสุดท้ายของ Nav2 (collision_monitor) ไปที่ cmd_vel_out (ค่าเริ่มต้น /cmd_vel_auto)
    -> twist_mux (priority ต่ำสุด) -> /cmd_vel  ทำให้เสียง/จอย/คีย์บอร์ด/E-stop แย่งได้เสมอ
    (ห้ามใช้ cmd_vel_nav: เป็น topic ภายในของ Nav2 ระหว่าง controller -> velocity_smoother)
  - bt_navigator default_server_timeout = server_timeout (200 ms) กัน Nav2 ยกเลิกเป้าหมายเองบน CPU ช้า
  - พารามิเตอร์ไม่ระบุ -> ใช้ของ lulugang_navigation ถ้ามี ไม่งั้นใช้ค่าเริ่มต้นของ nav2_bringup / slam_toolbox
"""
import os

from ament_index_python.packages import PackageNotFoundError, get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, GroupAction, IncludeLaunchDescription, LogInfo, OpaqueFunction
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from nav2_common.launch import RewrittenYaml


def _share(pkg):
    try:
        return get_package_share_directory(pkg)
    except PackageNotFoundError:
        return None


def _default(pkg, rel, fallback_pkg, fallback_rel):
    base = _share(pkg)
    if base and os.path.isfile(os.path.join(base, rel)):
        return os.path.join(base, rel)
    return os.path.join(get_package_share_directory(fallback_pkg), fallback_rel)


def _setup(context):
    mode = LaunchConfiguration('mode').perform(context)
    use_sim_time = LaunchConfiguration('use_sim_time').perform(context)
    nav_params = os.path.expanduser(LaunchConfiguration('nav_params').perform(context)) or _default(
        'lulugang_navigation', 'config/nav2_params.yaml', 'nav2_bringup', 'params/nav2_params.yaml')
    slam_params = os.path.expanduser(LaunchConfiguration('slam_params').perform(context)) or _default(
        'lulugang_navigation', 'config/slam.yaml', 'slam_toolbox', 'config/mapper_params_online_async.yaml')
    map_yaml = os.path.expanduser(LaunchConfiguration('map').perform(context))
    cmd_vel_out = LaunchConfiguration('cmd_vel_out').perform(context)
    server_timeout = LaunchConfiguration('server_timeout').perform(context)

    params = RewrittenYaml(source_file=nav_params, convert_types=True,
                           param_rewrites={'cmd_vel_out_topic': cmd_vel_out, 'use_sim_time': use_sim_time,
                                           # bt_navigator รอ planner/controller ตอบรับเป้าหมาย (ms): 20 ms สั้นเกินสำหรับ
                                           # CPU ช้า/โหมดประหยัดพลังงาน -> "Timed out ... compute_path_to_pose" แล้วยกเลิกเอง
                                           'default_server_timeout': server_timeout})
    nav2 = get_package_share_directory('nav2_bringup')
    actions = [LogInfo(msg=f'nav_stack: mode={mode} nav_params={nav_params} -> {cmd_vel_out}')]

    if mode == 'slam':
        actions.append(LogInfo(msg=f'nav_stack: slam_params={slam_params}'))
        actions.append(IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(
                get_package_share_directory('slam_toolbox'), 'launch', 'online_async_launch.py')),
            launch_arguments={'use_sim_time': use_sim_time, 'slam_params_file': slam_params}.items()))
        actions.append(IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(nav2, 'launch', 'navigation_launch.py')),
            launch_arguments={'use_sim_time': use_sim_time, 'params_file': params, 'autostart': 'true',
                              'use_composition': 'False'}.items()))
    elif mode == 'nav':
        if not os.path.isfile(map_yaml):
            raise RuntimeError(f'nav_stack: ไม่พบไฟล์แผนที่ {map_yaml!r}')
        actions.append(LogInfo(msg=f'nav_stack: map={map_yaml}'))
        actions.append(IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(nav2, 'launch', 'bringup_launch.py')),
            launch_arguments={'use_sim_time': use_sim_time, 'params_file': params, 'map': map_yaml,
                              'slam': 'False', 'autostart': 'true', 'use_composition': 'False'}.items()))
    else:
        raise RuntimeError(f"nav_stack: mode ต้องเป็น slam หรือ nav (ได้ {mode!r})")
    return [GroupAction(actions)]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('mode', default_value='slam', description='slam | nav'),
        DeclareLaunchArgument('map', default_value='', description='ไฟล์ .yaml ของแผนที่ (mode:=nav)'),
        DeclareLaunchArgument('use_sim_time', default_value='false'),
        DeclareLaunchArgument('nav_params', default_value='', description='ว่าง = lulugang_navigation/config/nav2_params.yaml'),
        DeclareLaunchArgument('slam_params', default_value='', description='ว่าง = lulugang_navigation/config/slam.yaml'),
        DeclareLaunchArgument('cmd_vel_out', default_value='/cmd_vel_auto'),
        DeclareLaunchArgument('server_timeout', default_value='200',
                              description='bt_navigator default_server_timeout (ms) แทนค่าในไฟล์พารามิเตอร์'),
        OpaqueFunction(function=_setup),
    ])
