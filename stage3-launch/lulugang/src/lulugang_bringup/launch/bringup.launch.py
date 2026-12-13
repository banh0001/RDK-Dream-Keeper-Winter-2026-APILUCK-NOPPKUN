# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare


def generate_launch_description():

    # หา path ของ ekf.yaml จาก package lulugang_ekf
    # FindPackageShare จะหา path จาก install directory ใน workspace
    ekf_config_path = PathJoinSubstitution(
        [FindPackageShare('lulugang_ekf'), 'config', 'ekf.yaml']
    )

    default_robot_launch_path = PathJoinSubstitution(
        [FindPackageShare('lulugang_bringup'), 'launch', 'default_robot.launch.py']
    )

    return LaunchDescription([

        DeclareLaunchArgument(
            name='base_serial_port',
            default_value='/dev/ttyACM0',
        ),

        DeclareLaunchArgument(
            name='odom_topic',
            default_value='/odom',
            # EKF จะ publish filtered odometry ออก topic นี้
            # nav2 และ slam_toolbox จะใช้ /odom นี้
            description='topic ที่ EKF จะ publish filtered odometry'
        ),

        Node(
            package='robot_localization',   # package ที่มี ekf_node
            executable='ekf_node',          # ชื่อ executable
            name='ekf_filter_node',         # ชื่อ node ใน ROS2
            output='screen',
            # parameters รับ list ของ dict หรือ path ไปยัง .yaml file
            # ที่นี่ส่ง path ไปยัง ekf.yaml ที่เราเขียน
            parameters=[ekf_config_path],

            # remappings เปลี่ยนชื่อ topic โดยไม่ต้องแก้ node
            # EKF publish ออก 'odometry/filtered' (ชื่อ default ของมัน)
            # remapping เปลี่ยนเป็น LaunchConfiguration('odom_topic') = '/odom'
            # ('ชื่อเดิม', 'ชื่อใหม่')
            remappings=[('odometry/filtered', LaunchConfiguration('odom_topic'))]
        ),

        # เรียก default_robot.launch.py พร้อมส่ง serial port ลงไป
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(default_robot_launch_path),
            # ส่ง argument ลงไปยัง default_robot.launch.py
            # ค่า base_serial_port ที่ผู้ใช้ส่งมาจะถูกส่งต่อลงไปอีกชั้น
            launch_arguments={
                'base_serial_port': LaunchConfiguration('base_serial_port')
            }.items()
        ),
    ])