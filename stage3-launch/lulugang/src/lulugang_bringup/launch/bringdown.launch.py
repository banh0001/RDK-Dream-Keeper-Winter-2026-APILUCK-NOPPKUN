# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
from launch import LaunchDescription
# LaunchDescription คือ "กล่อง" ที่ใส่ทุกอย่างที่จะ launch
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
# IncludeLaunchDescription = เรียก launch file อื่นมารวมด้วย
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
# LaunchConfiguration = ดึงค่าของตัวแปรที่ประกาศด้วย DeclareLaunchArgument
# PathJoinSubstitution = ต่อ path หลายชิ้นเข้าด้วยกัน (ทำงาน ณ เวลา launch)
from launch.launch_description_sources import PythonLaunchDescriptionSource
# PythonLaunchDescriptionSource = บอกว่า launch file ที่จะ include เป็นไฟล์ .py
from launch_ros.actions import Node
# Node = สั่งรัน ROS2 node หนึ่งตัว
from launch_ros.substitutions import FindPackageShare
# FindPackageShare = หาโฟลเดอร์ share/ ของ package ที่ install ไว้


def generate_launch_description():

    # หา path ของ ekf.yaml จาก package lulugang_ekf
    ekf_config_path = PathJoinSubstitution(
        [FindPackageShare('lulugang_ekf'), 'config', 'ekf.yaml']
    )

    # หา path ของ description.launch.py จาก package lulugang_description
    description_launch_path = PathJoinSubstitution(
        [FindPackageShare('lulugang_description'), 'launch', 'description.launch.py']
    )

    return LaunchDescription([

        # ===== Argument: serial port ของบอร์ด =====
        DeclareLaunchArgument(
            name='base_serial_port',
            default_value='/dev/ttyACM0',  # แก้ตรงนี้ถ้าพอร์ตต่างออกไป
            description='Serial port ที่ต่อกับ microcontroller'
        ),

        # ===== Argument: baudrate =====
        DeclareLaunchArgument(
            name='micro_ros_baudrate',
            default_value='921600',  # ต้องตรงกับที่ตั้งค่าใน firmware
            description='micro-ROS baudrate'
        ),

        # ===== Argument: ชื่อ topic odom ที่ EKF จะ publish =====
        DeclareLaunchArgument(
            name='odom_topic',
            default_value='/odom',
            description='EKF output odometry topic'
        ),

        # ===== Node: EKF กรอง odom + IMU =====
        Node(
            package='robot_localization',
            executable='ekf_node',
            name='ekf_filter_node',
            output='screen',
            parameters=[ekf_config_path],   # โหลด config จาก ekf.yaml
            remappings=[
                # robot_localization publish ที่ 'odometry/filtered' ตามค่า default
                # remappings เปลี่ยนชื่อ topic นั้นให้เป็น /odom แทน
                ('odometry/filtered', LaunchConfiguration('odom_topic'))
            ]
        ),

        # ===== Node: micro_ros_agent สื่อสารกับ firmware =====
        # Node นี้รับ data จาก firmware ผ่าน serial แล้วแปลงเป็น ROS2 topic
        Node(
            package='micro_ros_agent',
            executable='micro_ros_agent',
            name='micro_ros_agent',
            output='screen',
            arguments=[
                'serial',                                      # ใช้ serial port
                '--dev', LaunchConfiguration('base_serial_port'),
                '--baudrate', LaunchConfiguration('micro_ros_baudrate'),
            ],
        ),

        # ===== Include: description.launch.py =====
        # เปิด robot_state_publisher เพื่อ publish TF จาก URDF
        # ไม่มีการส่ง launch_arguments → ใช้ค่า default ทั้งหมด
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(description_launch_path)
        ),

        # ** ไม่มี sensors.launch.py / lasers.launch.py **
        # นั่นคือความแตกต่างหลักจาก bringup.launch.py

    ])
