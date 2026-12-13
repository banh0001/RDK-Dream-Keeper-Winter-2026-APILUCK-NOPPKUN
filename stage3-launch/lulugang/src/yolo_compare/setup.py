# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
from glob import glob
from setuptools import setup

package_name = 'yolo_compare'

setup(
    name=package_name,
    version='0.1.0',
    packages=[package_name],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml', 'README.md', 'run_compare.sh']),
        ('share/' + package_name + '/models', glob('models/*.onnx')),
    ],
    package_data={package_name: ['web/*']},
    include_package_data=True,
    install_requires=['setuptools'],
    zip_safe=False,
    maintainer='banh',
    maintainer_email='banh0001@users.noreply.github.com',
    description='YOLO11n BPU vs CPU benchmark on RDK X5 with a web dashboard',
    license='MIT',
    tests_require=['pytest'],
    entry_points={'console_scripts': ['yolo_compare = yolo_compare.server:main']},
)
