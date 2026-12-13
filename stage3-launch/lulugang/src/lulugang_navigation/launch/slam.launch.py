# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
# ============================================================
# import ที่จำเป็น — แต่ละบรรทัดดึง "เครื่องมือ" มาใช้
# ============================================================

from launch import LaunchDescription
# LaunchDescription = "กล่อง" ที่ใส่ทุกอย่างที่จะ launch

from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
# DeclareLaunchArgument = ประกาศตัวแปรที่รับจาก command line
# IncludeLaunchDescription = เรียก launch file อื่นมารวม

from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
# LaunchConfiguration = ดึงค่าของตัวแปรที่ประกาศไว้มาใช้
# PathJoinSubstitution = ต่อ path เข้าด้วยกัน เช่น folder/subfolder/file.py

from launch.launch_description_sources import PythonLaunchDescriptionSource
# PythonLaunchDescriptionSource = บอกว่าไฟล์ที่จะเรียกเป็น .py

from launch.conditions import IfCondition
# IfCondition = เงื่อนไข "ทำก็ต่อเมื่อ..." เช่น รัน rviz ก็ต่อเมื่อ rviz:=true

from launch_ros.substitutions import FindPackageShare
# FindPackageShare = หา path ของ package ที่ install ไว้ใน workspace

from launch_ros.actions import Node
# Node = สั่งรัน ROS2 node


def generate_launch_description():
    # ============================================================
    # ส่วนที่ 1: กำหนด path ของไฟล์ต่างๆ
    # PathJoinSubstitution ต่อ path เหมือน os.path.join ใน Python ทั่วไป
    # แต่ทำงาน ณ เวลา launch ไม่ใช่ตอน import
    # ============================================================

    # หา path ของ launch file ที่ติดมากับ slam_toolbox ใน jazzy
    # ผลลัพธ์: /opt/ros/jazzy/share/slam_toolbox/launch/online_async_launch.py
    slam_toolbox_launch = PathJoinSubstitution([
        FindPackageShare('slam_toolbox'),   # หา path ของ package slam_toolbox
        'launch',                           # โฟลเดอร์ launch
        'online_async_launch.py'            # ชื่อไฟล์
    ])

    # หา path ของ launch file nav2 ใน jazzy
    # ผลลัพธ์: /opt/ros/jazzy/share/nav2_bringup/launch/navigation_launch.py
    nav2_launch = PathJoinSubstitution([
        FindPackageShare('nav2_bringup'),
        'launch',
        'navigation_launch.py'
    ])

    # หา path ของ config ที่เราสร้างเอง
    # ผลลัพธ์: ~/lulugang/install/lulugang_navigation/share/lulugang_navigation/config/slam.yaml
    slam_config = PathJoinSubstitution([
        FindPackageShare('lulugang_navigation'),  # package ของเราเอง
        'config',
        'slam.yaml'
    ])

    nav2_config = PathJoinSubstitution([
        FindPackageShare('lulugang_navigation'),
        'config',
        'nav2_params.yaml'
    ])

    rviz_config = PathJoinSubstitution([
        FindPackageShare('lulugang_navigation'),
        'rviz',
        'nav.rviz'
    ])

    # ============================================================
    # ส่วนที่ 2: return LaunchDescription([...])
    # ทุกอย่างที่ใส่ใน [] คือสิ่งที่จะถูก launch
    # ============================================================
    return LaunchDescription([

        # --- ประกาศตัวแปรที่รับจาก command line ---
        # ทำให้ผู้ใช้สามารถส่งค่าตอน launch ได้
        # เช่น: ros2 launch ... slam.launch.py use_sim_time:=true

        DeclareLaunchArgument(
            name='use_sim_time',     # ชื่อตัวแปร (ใช้ใน command line)
            default_value='false',   # ค่า default ถ้าไม่ส่งมา
            # description ปรากฏตอนรัน: ros2 launch ... --show-args
            description='true ถ้าใช้กับ Gazebo simulation'
        ),

        DeclareLaunchArgument(
            name='rviz',
            default_value='false',
            description='true = เปิด rviz2 ขึ้นมาด้วย'
        ),

        # --- รัน slam_toolbox ---
        # IncludeLaunchDescription = เหมือนกับการไป "รัน" ไฟล์นั้น
        IncludeLaunchDescription(
            # บอกว่าจะรัน launch file อะไร
            PythonLaunchDescriptionSource(slam_toolbox_launch),

            # launch_arguments = ตัวแปรที่ส่งเข้าไปใน launch file นั้น
            # เหมือนการส่ง argument ให้ฟังก์ชัน
            launch_arguments={
                # ส่งค่า use_sim_time ที่รับมาจาก command line ต่อเข้าไปอีก
                # LaunchConfiguration('use_sim_time') = "เอาค่าของตัวแปร use_sim_time มาใช้"
                'use_sim_time':     LaunchConfiguration('use_sim_time'),

                # slam_params_file = บอก slam_toolbox ให้ใช้ config ของเรา
                # แทนที่จะใช้ default ของมัน
                'slam_params_file': slam_config,
            }.items()   # .items() แปลง dict เป็น list ของ (key, value) — จำเป็นต้องใส่
        ),

        # --- รัน nav2 ---
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(nav2_launch),
            launch_arguments={
                'use_sim_time': LaunchConfiguration('use_sim_time'),
                'params_file':  nav2_config,   # ใช้ nav2_params.yaml ของเรา
            }.items()
        ),

        # --- รัน rviz2 (เฉพาะเมื่อ rviz:=true) ---
        Node(
            package='rviz2',        # ชื่อ package
            executable='rviz2',     # ชื่อ executable (โปรแกรมที่จะรัน)
            name='rviz2',           # ชื่อ node ใน ROS2 (ตั้งเองได้)
            output='screen',        # แสดง log ออก terminal

            # arguments ส่งค่าให้โปรแกรมโดยตรง เหมือน command line args
            # rviz2 -d /path/to/nav.rviz
            arguments=['-d', rviz_config],

            # condition = เงื่อนไขการรัน
            # IfCondition จะรัน Node นี้ก็ต่อเมื่อค่าของ 'rviz' เป็น 'true'
            condition=IfCondition(LaunchConfiguration('rviz')),
        ),
    ])