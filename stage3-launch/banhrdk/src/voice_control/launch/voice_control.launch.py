# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""รันทุก node ของ voice_control

ros2 launch voice_control voice_control.launch.py                     # หุ่นจริง
ros2 launch voice_control voice_control.launch.py use_sim:=true       # Gazebo (use_sim_time)

arguments
  use_sim        : true = ใช้เวลา /clock จาก Gazebo
  use_twist_mux  : true = รัน twist_mux (cmd_vel_voice -> /cmd_vel)
                   false = executor ส่งตรงไป cmd_vel_out (ไม่มี twist_mux)
  cmd_vel_out    : topic ที่หุ่นรับ (ค่าเริ่มต้น /cmd_vel)
  start_asr / start_web / start_tts / start_rosbridge / start_camera / start_yolo / start_nav / use_llm : เปิด/ปิดแต่ละส่วน (เช่น ทดสอบ executor อย่างเดียว)
  params_file    : ไฟล์พารามิเตอร์ (ค่าเริ่มต้น config/voice_control.yaml)
  venv           : venv ที่ติดตั้ง requirements.txt (ค่าเริ่มต้น ~/banhrdk/.venv)
                   site-packages ของ venv จะถูกเพิ่มเข้า PYTHONPATH ให้ทุก node
"""
import os
import sys

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import AppendEnvironmentVariable, DeclareLaunchArgument, LogInfo
from launch.conditions import IfCondition, UnlessCondition
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution, PythonExpression
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    share = get_package_share_directory('voice_control')
    default_params = os.path.join(share, 'config', 'voice_control.yaml')
    twist_mux_params = os.path.join(share, 'config', 'twist_mux.yaml')

    use_sim = LaunchConfiguration('use_sim')
    use_twist_mux = LaunchConfiguration('use_twist_mux')
    cmd_vel_out = LaunchConfiguration('cmd_vel_out')
    params = LaunchConfiguration('params_file')
    sim_time = {'use_sim_time': ParameterValue(use_sim, value_type=bool)}

    args = [
        DeclareLaunchArgument('use_sim', default_value='false',
                              description='true เมื่อทดสอบใน Gazebo'),
        DeclareLaunchArgument('use_twist_mux', default_value='true'),
        DeclareLaunchArgument('cmd_vel_out', default_value='/cmd_vel'),
        DeclareLaunchArgument('params_file', default_value=default_params),
        DeclareLaunchArgument('start_asr', default_value='true'),
        DeclareLaunchArgument('start_web', default_value='true'),
        DeclareLaunchArgument('use_llm', default_value='true'),
        DeclareLaunchArgument('rosbridge_port', default_value='9090'),
        DeclareLaunchArgument('start_camera', default_value='true',
                              description='เปิด v4l2_camera (ถ้ารัน astra_apriltag อยู่แล้วให้ใส่ false แล้วใช้ /image_raw เดิม)'),
        DeclareLaunchArgument('video_device',
                              default_value='/dev/v4l/by-id/usb-Astra_Pro_HD_Camera_Astra_Pro_HD_Camera-video-index0'),
        DeclareLaunchArgument('camera_topic', default_value='/image_raw'),
        DeclareLaunchArgument('start_yolo', default_value='true',
                              description='YOLO ตรวจจับวัตถุ (ทำงานเฉพาะตอนมีคนเปิด YOLO บนหน้าเว็บ)'),
        DeclareLaunchArgument('start_rosbridge', default_value='true',
                              description='rosbridge สำหรับหน้า 3D (web_server proxy ไปที่ /rosbridge)'),
        DeclareLaunchArgument('start_tts', default_value='true',
                              description='เสียงตอบภาษาไทยจาก PC (ปิดแล้วมือถือใช้เสียงของเบราว์เซอร์)'),
        DeclareLaunchArgument('asr_engine', default_value='typhoon_realtime',
                              description='typhoon_realtime | whisper'),
        DeclareLaunchArgument('start_nav', default_value='true',
                              description='nav_node: สร้างแผนที่/เดินอัตโนมัติจากหน้าเว็บ (ต้องมี twist_mux)'),
        DeclareLaunchArgument('venv', default_value=os.path.expanduser('~/banhrdk/.venv')),
        AppendEnvironmentVariable('PYTHONPATH', PathJoinSubstitution([
            LaunchConfiguration('venv'), 'lib',
            f'python{sys.version_info.major}.{sys.version_info.minor}', 'site-packages'])),
    ]

    nodes = [
        Node(package='voice_control', executable='web_server', name='web_server',
             parameters=[params, sim_time,
                         {'rosbridge_url': ['ws://127.0.0.1:', LaunchConfiguration('rosbridge_port')],
                          'camera_topic': LaunchConfiguration('camera_topic')}],
             output='screen',
             condition=IfCondition(LaunchConfiguration('start_web'))),
        Node(package='voice_control', executable='asr_node', name='asr_node',
             parameters=[params, sim_time, {'engine': LaunchConfiguration('asr_engine')}],
             output='screen',
             condition=IfCondition(LaunchConfiguration('start_asr'))),
        # กล้อง Astra Pro (RGB ผ่าน UVC) -> /image_raw และ /image_raw/compressed (image_transport)
        Node(package='v4l2_camera', executable='v4l2_camera_node', name='v4l2_camera',
             parameters=[sim_time, {'video_device': LaunchConfiguration('video_device'),
                                    'image_size': [640, 480]}],
             remappings=[('image_raw', LaunchConfiguration('camera_topic'))],
             output='log', condition=IfCondition(LaunchConfiguration('start_camera'))),
        # rosbridge ฟังเฉพาะ localhost: มือถือเข้าผ่าน wss://<pc>:8443/rosbridge ของ web_server
        # prefix: สคริปต์ใช้ "#!/usr/bin/env python3" ซึ่งบางเครื่อง (มี PlatformIO ใน PATH) ได้ python ผิดตัว
        Node(package='rosbridge_server', executable='rosbridge_websocket', name='rosbridge_websocket',
             prefix='/usr/bin/python3',
             parameters=[sim_time, {'port': ParameterValue(LaunchConfiguration('rosbridge_port'), value_type=int),
                                    'address': '127.0.0.1'}], output='log',
             condition=IfCondition(LaunchConfiguration('start_rosbridge'))),
        # rosapi: ให้หน้าเว็บอ่าน parameter robot_description ของ robot_state_publisher ได้
        Node(package='rosapi', executable='rosapi_node', name='rosapi',
             prefix='/usr/bin/python3', parameters=[sim_time], output='log',
             condition=IfCondition(LaunchConfiguration('start_rosbridge'))),
        Node(package='voice_control', executable='yolo_node', name='yolo_node',
             parameters=[params, sim_time, {'camera_topic': LaunchConfiguration('camera_topic')}],
             output='screen', condition=IfCondition(LaunchConfiguration('start_yolo'))),
        Node(package='voice_control', executable='tts_node', name='tts_node',
             parameters=[params, sim_time], output='screen',
             condition=IfCondition(LaunchConfiguration('start_tts'))),
        Node(package='voice_control', executable='intent_node', name='intent_node',
             parameters=[params, sim_time,
                         {'use_llm': ParameterValue(LaunchConfiguration('use_llm'), value_type=bool)}],
             output='screen'),

        # executor -> /cmd_vel_voice -> twist_mux -> /cmd_vel
        Node(package='voice_control', executable='executor_node', name='executor_node',
             parameters=[params, sim_time, {'cmd_vel_topic': '/cmd_vel_voice',
                                            'shutdown_zero_topic': cmd_vel_out}],
             output='screen', condition=IfCondition(use_twist_mux)),
        Node(package='twist_mux', executable='twist_mux', name='twist_mux',
             parameters=[twist_mux_params, sim_time],
             remappings=[('cmd_vel_out', cmd_vel_out)], output='screen',
             condition=IfCondition(use_twist_mux)),

        # เดินตาม/ตามหาวัตถุ (YOLO + ไลดาร์)
        Node(package='voice_control', executable='behavior_node', name='behavior_node',
             parameters=[params, sim_time, {'cmd_vel_topic': '/cmd_vel_follow'}], output='screen',
             condition=IfCondition(PythonExpression(["'", use_twist_mux, "' == 'true' and '",
                                                     LaunchConfiguration('start_yolo'), "' == 'true'"]))),
        Node(package='voice_control', executable='behavior_node', name='behavior_node',
             parameters=[params, sim_time, {'cmd_vel_topic': cmd_vel_out}], output='screen',
             condition=IfCondition(PythonExpression(["'", use_twist_mux, "' != 'true' and '",
                                                     LaunchConfiguration('start_yolo'), "' == 'true'"]))),

        # สร้างแผนที่/เดินอัตโนมัติ: nav_node เปิด-ปิด nav_stack.launch.py เอง, Nav2 -> /cmd_vel_auto -> twist_mux
        Node(package='voice_control', executable='nav_node', name='nav_node',
             parameters=[params, sim_time], output='screen',
             condition=IfCondition(PythonExpression(["'", use_twist_mux, "' == 'true' and '",
                                                     LaunchConfiguration('start_nav'), "' == 'true'"]))),

        # จำตำแหน่งวัตถุที่กล้องเห็นลงแผนที่ ("ไปหาขวด" -> เดินไปตรงที่เคยเห็น)
        Node(package='voice_control', executable='object_memory_node', name='object_memory_node',
             parameters=[params, sim_time], output='screen',
             condition=IfCondition(PythonExpression(["'", use_twist_mux, "' == 'true' and '",
                                                     LaunchConfiguration('start_nav'), "' == 'true' and '",
                                                     LaunchConfiguration('start_yolo'), "' == 'true'"]))),

        # ไม่มี twist_mux: executor ส่งตรงไปที่หุ่น
        Node(package='voice_control', executable='executor_node', name='executor_node',
             parameters=[params, sim_time, {'cmd_vel_topic': cmd_vel_out}], output='screen',
             condition=UnlessCondition(use_twist_mux)),
        LogInfo(msg=['voice_control: use_sim=', use_sim, ' use_twist_mux=', use_twist_mux,
                     ' -> ', cmd_vel_out]),
    ]
    return LaunchDescription(args + nodes)
