# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
from glob import glob
import os

from setuptools import setup

package_name = 'voice_control'


def tree(src, dst):
    """data_files สำหรับทั้งโฟลเดอร์ (หน้า 3D ที่ build ด้วย vite -> web_ui/dist)"""
    out = []
    for root, _dirs, files in os.walk(src):
        if files:
            rel = os.path.relpath(root, src)
            out.append((os.path.normpath(os.path.join(dst, rel)),
                        [os.path.join(root, f) for f in files]))
    return out

setup(
    name=package_name,
    version='0.1.0',
    packages=[package_name],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml', 'requirements.txt', 'README.md']),
        (os.path.join('share', package_name, 'config'), glob('config/*.yaml')),
        (os.path.join('share', package_name, 'launch'), glob('launch/*.launch.py')),
        (os.path.join('share', package_name, 'web'), glob('web/*')),
    ] + tree('web_ui/dist', os.path.join('share', package_name, 'web_ui')),
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='Apiluck Noppkun',
    maintainer_email='banh0001@users.noreply.github.com',
    description='Thai voice control for a mecanum robot via phone',
    license='MIT',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'web_server = voice_control.web_server_node:main',
            'asr_node = voice_control.asr_node:main',
            'intent_node = voice_control.intent_node:main',
            'executor_node = voice_control.executor_node:main',
            'tts_node = voice_control.tts_node:main',
            'yolo_node = voice_control.yolo_node:main',
            'behavior_node = voice_control.behavior_node:main',
            'nav_node = voice_control.nav_node:main',
            'object_memory_node = voice_control.object_memory_node:main',
        ],
    },
)
