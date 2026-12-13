# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.conditions import IfCondition
from launch_ros.substitutions import FindPackageShare
from launch_ros.actions import Node


def generate_launch_description():

    # bringup_launch.py ของ nav2 จะรัน:
    #   map_server   → โหลดแผนที่จากไฟล์ .yaml
    #   amcl         → บอกตำแหน่งหุ่นยนต์บนแผนที่
    #   bt_navigator → รับ goal แล้วสั่ง navigate
    #   planner      → วางแผนเส้นทาง
    #   controller   → ส่ง cmd_vel ให้หุ่นยนต์เดิน
    #   costmap      → แผนที่สิ่งกีดขวาง
    nav2_bringup_launch = PathJoinSubstitution([
        FindPackageShare('nav2_bringup'),
        'launch',
        'bringup_launch.py'
    ])

    # default_map ชี้ไปยัง mymap.yaml ใน package ของเรา
    # ผู้ใช้สามารถ override ได้ตอน launch ด้วย map:=/path/to/other.yaml
    default_map = PathJoinSubstitution([
        FindPackageShare('lulugang_navigation'),
        'maps',
        'mymap.yaml'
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

    return LaunchDescription([

        DeclareLaunchArgument(
            name='use_sim_time',
            default_value='false',
            description='true ถ้าใช้กับ Gazebo simulation'
        ),

        DeclareLaunchArgument(
            name='rviz',
            default_value='false',
            description='true = เปิด rviz2'
        ),

        DeclareLaunchArgument(
            name='map',
            default_value=default_map,
            # default_value รับ PathJoinSubstitution ได้โดยตรง
            # ผู้ใช้เปลี่ยนแผนที่ได้ด้วย: map:=/path/to/other_map.yaml
            description='Path ของ .yaml ไฟล์แผนที่'
        ),

        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(nav2_bringup_launch),
            launch_arguments={
                # ส่ง path ของแผนที่ให้ nav2 — nav2 จะโหลด .yaml แล้วหา .pgm เอง
                'map':          LaunchConfiguration('map'),
                'use_sim_time': LaunchConfiguration('use_sim_time'),
                # ใช้ nav2_params.yaml ของเราแทน default ของ nav2
                'params_file':  nav2_config,
            }.items()
        ),

        Node(
            package='rviz2',
            executable='rviz2',
            name='rviz2',
            output='screen',
            arguments=['-d', rviz_config],
            condition=IfCondition(LaunchConfiguration('rviz')),
        ),
    ])