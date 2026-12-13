# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
# ============================================================
# import
# ============================================================
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
# OpaqueFunction = รัน Python function ตอน launch time
#                  ใช้เมื่อต้องการ if/else ในการตัดสินใจ

from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


# LiDAR model ที่รองรับ (มาจาก sllidar_ros2 package)
SLLIDAR_MODELS = ['a1', 'a2', 'a3', 'c1', 's1', 's2', 's3']

# baudrate ตาม launch file ของ sllidar_ros2 แต่ละรุ่น
SLLIDAR_BAUD = {'a1': 115200, 'a2': 115200, 'a3': 256000, 'c1': 460800,
                's1': 256000, 's2': 1000000, 's3': 1000000}


def launch_sllidar(context, *args, **kwargs):
    # ============================================================
    # ฟังก์ชันนี้ถูกเรียกตอน launch time จริงๆ
    # context = สภาพแวดล้อม ณ เวลา launch (เก็บค่า argument ทั้งหมด)
    # ============================================================

    # .perform(context) = ดึงค่าจริงๆ ออกมาเป็น string
    # ต่างจาก LaunchConfiguration('sensor') ที่ยังเป็น object ไม่ใช่ string
    # ต้องใช้ .perform() ถึงจะเอาไปทำ if/else ได้
    model = context.perform_substitution(LaunchConfiguration('sensor'))

    # ตรวจว่า model ที่ผู้ใช้ส่งมาอยู่ใน list ไหม
    if model not in SLLIDAR_MODELS:
        return []   # return list ว่าง = ไม่รัน node ใดเลย

    # รัน sllidar_node เองแทนการ include launch ของ sllidar_ros2
    # เพื่อใส่ respawn: ถ้า lidar timeout ตอนเปิดเครื่อง (SL_RESULT_OPERATION_TIMEOUT)
    # node จะเริ่มใหม่เองทุก 3 วินาที แทนที่จะตายถาวรแล้วไม่มี /scan
    return [Node(
        package='sllidar_ros2',
        executable='sllidar_node',
        name='sllidar_node',
        parameters=[{
            'channel_type': 'serial',
            'serial_port': context.perform_substitution(LaunchConfiguration('lidar_serial_port')),
            'serial_baudrate': SLLIDAR_BAUD[model],
            'frame_id': context.perform_substitution(LaunchConfiguration('frame_id')),
            'inverted': False,
            'angle_compensate': True,
        }],
        respawn=True,
        respawn_delay=3.0,
        output='screen',
    )]


def generate_launch_description():
    return LaunchDescription([

        DeclareLaunchArgument(
            name='sensor',
            default_value='c1',
            description='ชื่อ model ของ LiDAR เช่น c1, a1, s2',
            choices=SLLIDAR_MODELS   # ROS2 จะ validate ให้ ถ้าส่งค่านอก list จะ error ทันที
        ),

        DeclareLaunchArgument(
            name='frame_id',
            default_value='laser',
            description='ชื่อ TF frame ของ LiDAR ต้องตรงกับ URDF'
        ),

        DeclareLaunchArgument(
            name='lidar_serial_port',
            default_value='/dev/ttyUSB0',
            description='serial port ของ LiDAR'
        ),

        # OpaqueFunction จะเรียก launch_sllidar() ตอน launch time
        # ทำให้เราเขียน if/else ใน Python ได้ตามปกติ
        OpaqueFunction(function=launch_sllidar),
    ])