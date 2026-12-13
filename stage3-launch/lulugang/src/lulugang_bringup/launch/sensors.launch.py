# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
import os
# os.getenv อ่าน environment variable จาก shell ตอน import ไฟล์

from launch import LaunchDescription
from launch.actions import IncludeLaunchDescription
from launch.substitutions import PathJoinSubstitution, PythonExpression
# PythonExpression = คำนวณ Python expression ตอน launch time
#                    ผลลัพธ์ต้องเป็น string 'true' หรือ 'false'

from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch_ros.substitutions import FindPackageShare
from launch.conditions import IfCondition
# IfCondition รับ string 'true'/'false' แล้วตัดสินใจว่าจะรัน action นั้นไหม


def generate_launch_description():

    # อ่าน env var ตั้งแต่ต้น (ก่อน launch)
    # ถ้าตั้งไว้ใน .bashrc หรือ terminal จะได้ค่านั้น
    # ถ้าไม่ได้ตั้ง → ใช้ 'c1' เป็น default
    laser_sensor_name = os.getenv('LULUGANG_SCAN_SENSOR', 'c1')

    laser_launch_path = PathJoinSubstitution(
        [FindPackageShare('lulugang_bringup'), 'launch', 'lasers.launch.py']
    )

    return LaunchDescription([
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(laser_launch_path),

            # condition = เงื่อนไขการรัน
            # IfCondition รับค่า 'true' หรือ 'false'
            # PythonExpression คำนวณ Python expression ให้เป็น 'True'/'False'
            # ที่นี่ตรวจว่า laser_sensor_name ไม่ใช่ string ว่าง ""
            condition=IfCondition(
                PythonExpression(['"" != "', laser_sensor_name, '"'])
                # ประกอบเป็น: "" != "c1"  → True → รัน
                # ถ้า env var = ""       → "" != "" → False → ไม่รัน
            ),

            launch_arguments={
                'sensor': laser_sensor_name   # ส่งชื่อ model ไปให้ lasers.launch.py
            }.items()
        ),
    ])