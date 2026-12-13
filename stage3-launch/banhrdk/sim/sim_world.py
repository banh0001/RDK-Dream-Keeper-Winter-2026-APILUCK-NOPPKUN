#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""โลกจำลอง 2D แทนหุ่นจริง (RDK + ESP32) สำหรับทดสอบ SLAM / Nav2 / คำสั่งเสียง บน PC ที่ไม่มีการ์ดจอ

ทำหน้าที่แทนฝั่งบอร์ด:
  รับ   /cmd_vel (geometry_msgs/Twist จาก twist_mux)  -> ขยับหุ่นแบบ mecanum (vx, vy, wz) ชนผนังแล้วหยุด
  ส่ง   /odom (nav_msgs/Odometry) + TF odom -> base_footprint   (แทน EKF)
        /scan (sensor_msgs/LaserScan, frame "laser")              (แทน RPLidar A1: 360 จุด 10 Hz)
        /sim/ground_truth (geometry_msgs/PoseStamped, frame "world") ตำแหน่งจริง ใช้วัดว่าไปถึงแม่นแค่ไหน
  URDF/TF ของตัวหุ่นมาจาก lulugang_description (robot_state_publisher) ตัวเดียวกับหุ่นจริง

โลก:  ค่าเริ่มต้น = บ้านจำลอง 8 x 6 m (ห้องนั่งเล่น ห้องนอน ครัว มีประตู โต๊ะ โซฟา เตียง เคาน์เตอร์)
      --map ~/maps/mymap.yaml = ใช้แผนที่ที่บันทึกไว้เป็นผนังแทน

  /usr/bin/python3 sim_world.py [--map file.yaml] [--start x y yaw_deg] [--odom-noise 0.02]
"""
import argparse
import math
import os
import random
import time

import numpy as np
import rclpy
from geometry_msgs.msg import PoseStamped, TransformStamped, Twist
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from tf2_ros import Buffer, TransformBroadcaster, TransformListener

RES = 0.02          # m/ช่อง ของ grid โลก

# ---------------------------------------------------------------- บ้านจำลอง (หน่วยเมตร)
WALLS = [  # (x1, y1, x2, y2) ผนังหนา 0.1 m
    (0, 0, 8, 0), (8, 0, 8, 6), (8, 6, 0, 6), (0, 6, 0, 0),           # ผนังนอก
    (4.5, 0, 4.5, 2.2), (4.5, 3.2, 4.5, 6),                            # ห้องนั่งเล่น | ครัว (ประตู y 2.2-3.2)
    (0, 3.6, 1.6, 3.6), (2.6, 3.6, 4.5, 3.6),                          # ห้องนั่งเล่น | ห้องนอน (ประตู x 1.6-2.6)
]
BOXES = [  # (x1, y1, x2, y2) เฟอร์นิเจอร์
    (2.6, 0.7, 3.6, 1.5),      # โต๊ะ (ห้องนั่งเล่น)
    (0.1, 0.6, 0.7, 2.4),      # โซฟา
    (0.1, 4.5, 2.1, 5.9),      # เตียง (ห้องนอน)
    (3.6, 5.3, 4.4, 5.9),      # ตู้เสื้อผ้า
    (7.3, 0.8, 7.9, 4.0),      # เคาน์เตอร์ครัว
    (5.6, 2.6, 6.4, 3.4),      # โต๊ะกินข้าว
]
HOUSE_START = (1.5, 2.6, 0.0)


def house_grid():
    x0, y0, x1, y1 = -0.4, -0.4, 8.4, 6.4
    w, h = int(round((x1 - x0) / RES)), int(round((y1 - y0) / RES))
    occ = np.zeros((h, w), bool)
    xs = x0 + (np.arange(w) + 0.5) * RES
    ys = y0 + (np.arange(h) + 0.5) * RES
    X, Y = np.meshgrid(xs, ys)
    for ax, ay, bx, by in WALLS:
        dx, dy = bx - ax, by - ay
        t = np.clip(((X - ax) * dx + (Y - ay) * dy) / (dx * dx + dy * dy), 0, 1)
        occ |= np.hypot(X - (ax + t * dx), Y - (ay + t * dy)) <= 0.05
    for ax, ay, bx, by in BOXES:
        occ |= (X >= ax) & (X <= bx) & (Y >= ay) & (Y <= by)
    return occ, x0, y0


def map_grid(yaml_path, unknown_is_wall=True):
    """แผนที่ ROS (.yaml + .pgm) -> grid occ (แถว 0 = y ต่ำสุด)"""
    import cv2
    import yaml
    with open(os.path.expanduser(yaml_path)) as f:
        meta = yaml.safe_load(f)
    img_path = meta['image']
    if not os.path.isabs(img_path):
        img_path = os.path.join(os.path.dirname(os.path.expanduser(yaml_path)), img_path)
    img = cv2.imread(img_path, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise SystemExit(f'อ่านภาพแผนที่ {img_path} ไม่ได้')
    p = (255 - img.astype(np.float32)) / 255.0 if not meta.get('negate') else img.astype(np.float32) / 255.0
    occ = p > meta.get('occupied_thresh', 0.65)
    if unknown_is_wall:                 # ไม่รู้จัก (เทา) = ผนัง กันหุ่นหลุดออกนอกแผนที่ที่สแกนไม่ครบ
        occ = p >= meta.get('free_thresh', 0.196)
    occ = np.flipud(occ)
    r = float(meta['resolution'])
    k = max(1, int(round(r / RES)))
    occ = np.kron(occ, np.ones((k, k), bool))           # ขยายเป็นความละเอียดของ sim
    return occ, float(meta['origin'][0]), float(meta['origin'][1]), r / k


def wrap(a):
    return math.atan2(math.sin(a), math.cos(a))


class SimWorld(Node):
    def __init__(self, a):
        super().__init__('sim_world')
        if a.map:
            self.occ, self.ox, self.oy, self.res = map_grid(a.map, not a.unknown_free)
            start = a.start or self._free_spot()
        else:
            self.occ, self.ox, self.oy = house_grid()
            self.res = RES
            start = a.start or (HOUSE_START[0], HOUSE_START[1], math.degrees(HOUSE_START[2]))
        self.h, self.w = self.occ.shape
        self.radius = a.radius
        self.x, self.y, self.th = start[0], start[1], math.radians(start[2])
        self.start = (self.x, self.y, self.th)
        self.ox_, self.oy_, self.oth = 0.0, 0.0, 0.0      # odom (เริ่มที่ 0 เหมือน EKF จริง)
        self.v = np.zeros(3)                               # ความเร็วจริง (vx, vy, wz) เฟรมหุ่น
        self.cmd = np.zeros(3)
        self.cmd_t = 0.0
        self.noise = a.odom_noise
        self.acc = np.array([1.5, 1.5, 3.0])
        self.bumps = 0
        self.n_rays = a.rays
        self.angles = -math.pi + np.arange(self.n_rays) * (2 * math.pi / self.n_rays)
        self.steps = np.arange(0.12, a.range_max, self.res * 0.9)
        self.range_max = a.range_max
        self.laser = None                                   # (x, y, yaw) ของ laser บน base_footprint

        self.create_subscription(Twist, '/cmd_vel', self._on_cmd, 10)
        self.pub_odom = self.create_publisher(Odometry, '/odom', 10)
        self.pub_scan = self.create_publisher(LaserScan, '/scan', qos_profile_sensor_data)
        self.pub_gt = self.create_publisher(PoseStamped, '/sim/ground_truth', 10)
        self.tfb = TransformBroadcaster(self)
        self.tf_buf = Buffer()
        self.tf_lis = TransformListener(self.tf_buf, self)
        self.dt = 1.0 / 50.0
        self.last = time.monotonic()
        self.create_timer(self.dt, self._step)
        self.create_timer(1.0 / a.scan_hz, self._scan)
        self.create_timer(0.1, self._gt)
        self.get_logger().info(
            f'โลกจำลอง {"แผนที่ " + a.map if a.map else "บ้าน 8x6 m"} · เริ่มที่ ({self.x:.2f}, {self.y:.2f}, '
            f'{math.degrees(self.th):.0f}°) · /scan {self.n_rays} จุด {a.scan_hz:g} Hz · odom noise {self.noise}')

    # ------------------------------------------------------------ โลก
    def _cell(self, x, y):
        return np.floor((np.asarray(x) - self.ox) / self.res).astype(int), \
            np.floor((np.asarray(y) - self.oy) / self.res).astype(int)

    def _occupied(self, x, y):
        cx, cy = self._cell(x, y)
        inside = (cx >= 0) & (cx < self.w) & (cy >= 0) & (cy < self.h)
        out = np.ones(np.shape(cx), bool)
        out[inside] = self.occ[cy[inside], cx[inside]]
        return out

    def _collides(self, x, y):
        a = np.linspace(0, 2 * math.pi, 24, endpoint=False)
        px = np.concatenate([[x], x + self.radius * np.cos(a), x + 0.6 * self.radius * np.cos(a)])
        py = np.concatenate([[y], y + self.radius * np.sin(a), y + 0.6 * self.radius * np.sin(a)])
        return bool(self._occupied(px, py).any())

    def _free_spot(self):
        ys, xs = np.nonzero(~self.occ)
        for _ in range(2000):
            i = random.randrange(len(xs))
            x, y = self.ox + (xs[i] + .5) * self.res, self.oy + (ys[i] + .5) * self.res
            if not self._collides_static(x, y):
                return (x, y, 0.0)
        raise SystemExit('หาที่ว่างวางหุ่นไม่ได้ ระบุ --start x y yaw เอง')

    def _collides_static(self, x, y):
        a = np.linspace(0, 2 * math.pi, 24, endpoint=False)
        return bool(self._occupied(x + 0.3 * np.cos(a), y + 0.3 * np.sin(a)).any() or self._occupied([x], [y]).any())

    # ------------------------------------------------------------ การเคลื่อนที่
    def _on_cmd(self, m):
        self.cmd = np.array([m.linear.x, m.linear.y, m.angular.z])
        self.cmd_t = time.monotonic()

    def _step(self):
        now = time.monotonic()
        dt = min(now - self.last, 0.1)
        self.last = now
        target = self.cmd if now - self.cmd_t < 0.5 else np.zeros(3)     # ไม่มีคำสั่ง 0.5 s -> หยุด (เหมือน firmware)
        dv = np.clip(target - self.v, -self.acc * dt, self.acc * dt)
        self.v = self.v + dv
        vx, vy, wz = self.v
        c, s = math.cos(self.th), math.sin(self.th)
        nx = self.x + (vx * c - vy * s) * dt
        ny = self.y + (vx * s + vy * c) * dt
        nth = wrap(self.th + wz * dt)
        if self._collides(nx, ny):
            if abs(vx) + abs(vy) > 0.02:
                self.bumps += 1
                if self.bumps % 20 == 1:
                    self.get_logger().warn(f'ชนผนัง/ของ ที่ ({self.x:.2f}, {self.y:.2f})')
            self.v[:2] = 0.0
            nx, ny = self.x, self.y
        moved = np.array([(nx - self.x) * c + (ny - self.y) * s, -(nx - self.x) * s + (ny - self.y) * c,
                          wrap(nth - self.th)])
        self.x, self.y, self.th = nx, ny, nth
        # odom = การเคลื่อนที่ที่ล้อ "เห็น" (+ คลาดเคลื่อนได้ถ้าตั้ง noise)
        if self.noise > 0 and np.any(moved):
            moved = moved * (1 + np.random.normal(0, self.noise, 3))
        oc, os_ = math.cos(self.oth), math.sin(self.oth)
        self.ox_ += moved[0] * oc - moved[1] * os_
        self.oy_ += moved[0] * os_ + moved[1] * oc
        self.oth = wrap(self.oth + moved[2])
        self._publish_odom(vx if moved[0] else 0.0, vy if moved[1] else 0.0, wz)

    def _publish_odom(self, vx, vy, wz):
        stamp = self.get_clock().now().to_msg()
        qz, qw = math.sin(self.oth / 2), math.cos(self.oth / 2)
        t = TransformStamped()
        t.header.stamp, t.header.frame_id, t.child_frame_id = stamp, 'odom', 'base_footprint'
        t.transform.translation.x, t.transform.translation.y = self.ox_, self.oy_
        t.transform.rotation.z, t.transform.rotation.w = qz, qw
        self.tfb.sendTransform(t)
        o = Odometry()
        o.header.stamp, o.header.frame_id, o.child_frame_id = stamp, 'odom', 'base_footprint'
        o.pose.pose.position.x, o.pose.pose.position.y = self.ox_, self.oy_
        o.pose.pose.orientation.z, o.pose.pose.orientation.w = qz, qw
        o.twist.twist.linear.x, o.twist.twist.linear.y, o.twist.twist.angular.z = float(vx), float(vy), float(wz)
        o.pose.covariance[0] = o.pose.covariance[7] = 0.01
        o.pose.covariance[35] = 0.02
        self.pub_odom.publish(o)

    # ------------------------------------------------------------ lidar
    def _laser_pose(self):
        if self.laser is None:
            try:
                tr = self.tf_buf.lookup_transform('base_footprint', 'laser', rclpy.time.Time())
                q = tr.transform.rotation
                self.laser = (tr.transform.translation.x, tr.transform.translation.y,
                              math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z)))
                self.get_logger().info(f'laser บนหุ่น: x={self.laser[0]:.3f} y={self.laser[1]:.3f} '
                                       f'yaw={math.degrees(self.laser[2]):.0f}° (จาก URDF)')
            except Exception:  # noqa: BLE001  ยังไม่มี robot_state_publisher
                return 0.083, 0.0, 0.0
        return self.laser

    def _scan(self):
        lx, ly, lyaw = self._laser_pose()
        c, s = math.cos(self.th), math.sin(self.th)
        sx, sy = self.x + lx * c - ly * s, self.y + lx * s + ly * c
        ang = self.th + lyaw + self.angles
        px = sx + np.outer(np.cos(ang), self.steps)
        py = sy + np.outer(np.sin(ang), self.steps)
        hit = self._occupied(px, py)
        first = np.where(hit.any(1), hit.argmax(1), -1)
        r = np.where(first >= 0, self.steps[np.maximum(first, 0)], np.inf)
        r = np.where(np.isfinite(r), r + np.random.normal(0, 0.008, r.shape), r)
        m = LaserScan()
        m.header.stamp = self.get_clock().now().to_msg()
        m.header.frame_id = 'laser'
        m.angle_min = float(self.angles[0])
        m.angle_increment = float(2 * math.pi / self.n_rays)
        m.angle_max = float(self.angles[-1])
        m.scan_time = 0.1
        m.range_min, m.range_max = 0.15, float(self.range_max)
        m.ranges = [float(v) for v in r]
        self.pub_scan.publish(m)

    def _gt(self):
        p = PoseStamped()
        p.header.stamp = self.get_clock().now().to_msg()
        p.header.frame_id = 'world'
        p.pose.position.x, p.pose.position.y = self.x, self.y
        p.pose.orientation.z, p.pose.orientation.w = math.sin(self.th / 2), math.cos(self.th / 2)
        self.pub_gt.publish(p)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--map', default='', help='ใช้แผนที่ .yaml เป็นผนัง (ว่าง = บ้านจำลอง)')
    ap.add_argument('--unknown-free', action='store_true', help='--map: พื้นที่ไม่รู้จัก = ว่าง (ค่าเริ่มต้น = ผนัง)')
    ap.add_argument('--start', type=float, nargs=3, metavar=('X', 'Y', 'YAW_DEG'))
    ap.add_argument('--radius', type=float, default=0.2, help='รัศมีหุ่นสำหรับชน (m)')
    ap.add_argument('--odom-noise', type=float, default=0.0, help='สัดส่วนคลาดเคลื่อนของ odom เช่น 0.02')
    ap.add_argument('--rays', type=int, default=360)
    ap.add_argument('--scan-hz', type=float, default=10.0)
    ap.add_argument('--range-max', type=float, default=12.0)
    a, ros_args = ap.parse_known_args()
    rclpy.init(args=ros_args)
    node = SimWorld(a)
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
