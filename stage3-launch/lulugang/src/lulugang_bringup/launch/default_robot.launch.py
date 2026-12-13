# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare


def generate_launch_description():

    # หา path ของ launch file ใน package อื่น
    sensors_launch_path = PathJoinSubstitution(
        [FindPackageShare('lulugang_bringup'), 'launch', 'sensors.launch.py']
    )
    description_launch_path = PathJoinSubstitution(
        [FindPackageShare('lulugang_description'), 'launch', 'description.launch.py']
    )

    return LaunchDescription([

        DeclareLaunchArgument(
            name='base_serial_port',
            default_value='/dev/ttyUSB0',
            # /dev/ttyACM0 คือ serial port ของ microcontroller
            # ESP32/Arduino มักปรากฏเป็น ACM0, ACM1, ...
            # ดูได้ด้วย: ls /dev/ttyACM*
            description='serial port ของบอร์ด microcontroller'
        ),

        DeclareLaunchArgument(
            name='micro_ros_baudrate',
            default_value='921600',
            # baudrate ต้องตรงกับที่ตั้งใน firmware
            # 921600 คือค่าที่ micro-ROS ใช้บ่อย
            description='baudrate ต้องตรงกับ firmware'
        ),

        # micro_ros_agent คือ "ล่าม" ระหว่าง ROS2 กับ firmware
        # firmware ส่งข้อมูลผ่าน serial → agent แปลงเป็น ROS2 topic/service
        Node(
            package='micro_ros_agent',
            executable='micro_ros_agent',
            name='micro_ros_agent',
            output='screen',
            # arguments คือ command line args ที่ส่งให้โปรแกรม
            # เทียบเท่ากับพิมพ์: micro_ros_agent serial --dev /dev/ttyACM0 --baudrate 921600
            arguments=[
                'serial',                                     # โหมด: serial port
                '--dev',      LaunchConfiguration('base_serial_port'),   # port
                '--baudrate', LaunchConfiguration('micro_ros_baudrate'), # speed
            ],
        ),

        # เรียก description.launch.py → โหลด URDF + publish TF
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(description_launch_path)
            # ไม่ส่ง launch_arguments → ใช้ default ทั้งหมดของ description
        ),

        # เรียก sensors.launch.py → เปิด LiDAR
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(sensors_launch_path)
        ),
    ])