#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""ROS 2 (Jazzy) relay for yolo_bpu_server.py — runs INSIDE the lulugang container.

publishes (same as voice_control yolo_node / v4l2_camera on the PC):
  /yolo/detections         std_msgs/String JSON {stamp,w,h,ms,dets:[{cls,name,th,conf,box,dist,dist_src,bearing}]}
                           dist = ระยะจากกล้อง (m) จาก lidar (/scan) หรือประมาณจากขนาด (object_range.py)
  /yolo/detections_msg     vision_msgs/Detection2DArray
  /yolo/status             std_msgs/String JSON
  /image_raw/compressed    sensor_msgs/CompressedImage (only while someone subscribes)
"""
import json
import math
import socket
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from rclpy.time import Time
from rcl_interfaces.msg import ParameterDescriptor
from sensor_msgs.msg import CompressedImage, LaserScan
from std_msgs.msg import String

from coco_th import thai_name
from object_range import RangeEstimator

try:
    import tf2_ros
except ImportError:
    tf2_ros = None

try:
    from vision_msgs.msg import Detection2D, Detection2DArray, ObjectHypothesisWithPose
except ImportError:
    Detection2DArray = None


class YoloRelay(Node):
    def __init__(self):
        super().__init__('yolo_bpu_relay')
        self.declare_parameter('port', 5600)
        self.declare_parameter('camera_topic', '/image_raw')
        self.declare_parameter('frame_id', 'camera_link')
        # ระยะวัตถุ: มุมมองกล้อง + ตำแหน่งกล้องบน base_link (วัดจริงแล้วแก้ได้)
        self.declare_parameter('camera_hfov_deg', 60.0, ParameterDescriptor(dynamic_typing=True))
        self.declare_parameter('camera_x', 0.15, ParameterDescriptor(dynamic_typing=True))
        self.declare_parameter('camera_y', 0.0, ParameterDescriptor(dynamic_typing=True))
        self.declare_parameter('scan_topic', '/scan')
        self.declare_parameter('base_frame', 'base_link')
        # ถ้าหา TF ของ lidar ไม่เจอ ใช้ค่านี้ (จาก URDF lidar_to_base)
        self.declare_parameter('lidar_fallback', [0.083, 0.0, 0.0])
        g = lambda n: self.get_parameter(n).value
        self.ranger = RangeEstimator(hfov_deg=float(g('camera_hfov_deg')), cam_x=float(g('camera_x')),
                                     cam_y=float(g('camera_y')))
        self.base_frame = g('base_frame')
        self.lidar_pose = None
        self.scan_at = 0.0
        self.tf_buf = None
        if tf2_ros is not None:
            self.tf_buf = tf2_ros.Buffer()
            self.tf_listener = tf2_ros.TransformListener(self.tf_buf, self)
        self.create_subscription(LaserScan, g('scan_topic'), self._on_scan, qos_profile_sensor_data)
        port = self.get_parameter('port').value
        self.frame_id = self.get_parameter('frame_id').value
        topic = self.get_parameter('camera_topic').value.rstrip('/') + '/compressed'

        self.pub_json = self.create_publisher(String, '/yolo/detections', 10)
        self.pub_msg = (self.create_publisher(Detection2DArray, '/yolo/detections_msg', 10)
                        if Detection2DArray else None)
        self.pub_status = self.create_publisher(String, '/yolo/status', 10)
        self.pub_img = self.create_publisher(CompressedImage, topic, qos_profile_sensor_data)

        self.sd = self._udp(port)
        self.si = self._udp(port + 1)
        self.last_ms = None
        self.create_timer(0.005, self._poll)
        self.create_timer(2.0, self._status)
        self.get_logger().info(f'listening udp {port}/{port + 1} -> /yolo/detections, {topic}')

    def _lidar_pose(self, frame):
        if self.lidar_pose is not None:
            return self.lidar_pose
        if self.tf_buf is not None:
            try:
                t = self.tf_buf.lookup_transform(self.base_frame, frame, Time())
                q = t.transform.rotation
                yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
                self.lidar_pose = (t.transform.translation.x, t.transform.translation.y, yaw)
                self.get_logger().info(f'lidar pose จาก TF {self.base_frame}->{frame}: '
                                       f'x={self.lidar_pose[0]:.3f} y={self.lidar_pose[1]:.3f} '
                                       f'yaw={math.degrees(yaw):.0f}°')
                return self.lidar_pose
            except Exception:   # noqa: BLE001  ยังไม่มี TF -> ใช้ค่าสำรองไปก่อน
                pass
        return tuple(self.get_parameter('lidar_fallback').value)

    def _on_scan(self, msg):
        self.ranger.set_scan(msg.ranges, msg.angle_min, msg.angle_increment,
                             self._lidar_pose(msg.header.frame_id), range_min=max(msg.range_min, 0.05),
                             range_max=msg.range_max or None)
        self.scan_at = time.monotonic()

    @staticmethod
    def _udp(port):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(('127.0.0.1', port))
        s.setblocking(False)
        return s

    @staticmethod
    def _latest(sock):
        data = None
        while True:
            try:
                data = sock.recv(65535)
            except BlockingIOError:
                return data

    def _poll(self):
        stamp = self.get_clock().now().to_msg()
        jpg = self._latest(self.si)
        if jpg and self.pub_img.get_subscription_count():
            m = CompressedImage()
            m.header.stamp, m.header.frame_id, m.format, m.data = stamp, self.frame_id, 'jpeg', jpg
            self.pub_img.publish(m)

        raw = self._latest(self.sd)
        if not raw:
            return
        d = json.loads(raw)
        if self.ranger.pts and time.monotonic() - self.scan_at > 1.0:
            self.ranger.pts = []                       # scan เก่าเกิน -> ไม่ใช้ lidar
        for det in d['dets']:
            det['th'] = thai_name(det['name'])
            r = self.ranger.estimate(det['box'], d.get('w', 640), d.get('h', 480), det['name'])
            det['dist'], det['dist_src'], det['bearing'] = r['dist'], r['src'], r['bearing']
        d['stamp'] = stamp.sec + stamp.nanosec * 1e-9
        self.last_ms = d.get('ms')
        self.pub_json.publish(String(data=json.dumps(d, ensure_ascii=False)))

        if self.pub_msg is not None and self.pub_msg.get_subscription_count():
            arr = Detection2DArray()
            arr.header.stamp, arr.header.frame_id = stamp, self.frame_id
            for det in d['dets']:
                x1, y1, x2, y2 = det['box']
                o = Detection2D()
                o.header = arr.header
                o.bbox.center.position.x, o.bbox.center.position.y = (x1 + x2) / 2, (y1 + y2) / 2
                o.bbox.size_x, o.bbox.size_y = x2 - x1, y2 - y1
                h = ObjectHypothesisWithPose()
                h.hypothesis.class_id, h.hypothesis.score = det['name'], det['conf']
                o.results.append(h)
                arr.detections.append(o)
            self.pub_msg.publish(arr)

    def _status(self):
        self.pub_status.publish(String(data=json.dumps(
            {'state': 'running' if self.last_ms is not None else 'loading',
             'model': 'yolo11n BPU (RDK X5)', 'ms': self.last_ms})))


def main():
    rclpy.init()
    node = YoloRelay()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
