#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""สถานะการประมวลผลของ RDK X5 -> /rdk/status (std_msgs/String JSON, 1 Hz)

รันใน container lulugang (privileged จึงอ่าน /proc, /sys ของบอร์ดได้) โดย run_robot.sh
ส่ง: CPU รวม/ต่อคอร์, RAM, อุณหภูมิ CPU/DDR, BPU load, YOLO (fps, ms, จำนวนวัตถุ),
     ความถี่ของ topic หลัก (/scan, /odom, /odom/unfiltered, /imu/data)
หน้าเว็บ voice_control แสดงเป็นการ์ด "RDK X5" แบบเรียลไทม์
"""
import glob
import json
import os
import socket
import time
from collections import deque

import rclpy
from nav_msgs.msg import Odometry
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Imu, LaserScan
from std_msgs.msg import String


def read(path, default=None):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def cpu_times():
    """[(busy, total)] ตัวแรก = รวมทุกคอร์ ตามด้วยทีละคอร์"""
    out = []
    for line in (read('/proc/stat', '') or '').splitlines():
        if not line.startswith('cpu'):
            break
        v = [int(x) for x in line.split()[1:]]
        idle = v[3] + (v[4] if len(v) > 4 else 0)
        out.append((sum(v) - idle, sum(v)))
    return out


def meminfo():
    m = {}
    for line in (read('/proc/meminfo', '') or '').splitlines():
        k, _, rest = line.partition(':')
        m[k] = int(rest.split()[0]) if rest.split() else 0
    total, avail = m.get('MemTotal', 0), m.get('MemAvailable', 0)
    return {'used_mb': round((total - avail) / 1024), 'total_mb': round(total / 1024),
            'pct': round(100 * (total - avail) / total, 1) if total else None}


def temps():
    out = {}
    for z in sorted(glob.glob('/sys/class/thermal/thermal_zone*')):
        t, v = read(z + '/type'), read(z + '/temp')
        if t and v and v.lstrip('-').isdigit():
            out[t.replace('thermal-', '')] = round(int(v) / 1000, 1)
    return out


def bpu():
    out = []
    for d in sorted(glob.glob('/sys/devices/system/bpu/bpu[0-9]*')):
        ratio = read(d + '/ratio')
        freq = None
        for f in glob.glob(d + '/devfreq/*/cur_freq'):
            v = read(f)
            freq = round(int(v) / 1e6) if v and v.isdigit() else None
        out.append({'load': int(ratio) if ratio and ratio.isdigit() else None, 'mhz': freq})
    return out


class Rate:
    """นับข้อความใน 3 วินาทีล่าสุด -> Hz"""
    def __init__(self, window=3.0):
        self.t, self.window = deque(), window

    def tick(self):
        self.t.append(time.monotonic())

    def hz(self):
        now = time.monotonic()
        while self.t and now - self.t[0] > self.window:
            self.t.popleft()
        if len(self.t) < 2:
            return 0.0
        return round((len(self.t) - 1) / max(now - self.t[0], 1e-3), 1)


class RdkMonitor(Node):
    TOPICS = (('/scan', LaserScan), ('/odom', Odometry), ('/odom/unfiltered', Odometry), ('/imu/data', Imu))

    def __init__(self):
        super().__init__('rdk_monitor')
        self.declare_parameter('period', 1.0)
        self.pub = self.create_publisher(String, '/rdk/status', 10)
        self.rates = {}
        for topic, typ in self.TOPICS:
            r = self.rates[topic] = Rate()
            self.create_subscription(typ, topic, lambda _m, r=r: r.tick(), qos_profile_sensor_data)
        self.yolo_rate, self.yolo_ms, self.yolo_last = Rate(), deque(maxlen=30), None
        self.create_subscription(String, '/yolo/detections', self._on_yolo, 5)
        self.yolo_state = None
        self.create_subscription(String, '/yolo/status', self._on_yolo_status, 5)
        self.prev = cpu_times()
        self.host = socket.gethostname()
        self.create_timer(float(self.get_parameter('period').value), self._tick)
        self.get_logger().info('rdk_monitor -> /rdk/status')

    def _on_yolo(self, msg):
        try:
            d = json.loads(msg.data)
        except ValueError:
            return
        self.yolo_rate.tick()
        if d.get('ms') is not None:
            self.yolo_ms.append(float(d['ms']))
        self.yolo_last = (time.monotonic(), d)

    def _on_yolo_status(self, msg):
        try:
            self.yolo_state = json.loads(msg.data)
        except ValueError:
            pass

    def _yolo(self):
        out = {'fps': self.yolo_rate.hz(),
               'ms': round(sum(self.yolo_ms) / len(self.yolo_ms), 1) if self.yolo_ms else None,
               'state': (self.yolo_state or {}).get('state'), 'model': (self.yolo_state or {}).get('model')}
        if self.yolo_last and time.monotonic() - self.yolo_last[0] < 2.0:
            dets = self.yolo_last[1].get('dets', [])
            counts = {}                                 # ชื่อ -> [จำนวน, ระยะใกล้สุด, แหล่งระยะ]
            for x in dets:
                k = x.get('th') or x.get('name')
                c = counts.setdefault(k, [0, None, None])
                c[0] += 1
                if x.get('dist') is not None and (c[1] is None or x['dist'] < c[1]):
                    c[1], c[2] = x['dist'], x.get('dist_src')
            out['objects'] = [[k, *v] for k, v in sorted(counts.items(), key=lambda kv: -kv[1][0])[:6]]
            out['n'] = len(dets)
        else:
            out['objects'], out['n'] = [], 0
            if out['fps'] == 0 and not out['state']:
                out['state'] = 'off'
        return out

    def _tick(self):
        now = cpu_times()
        pct = [round(100 * (b1 - b0) / (t1 - t0), 1) if t1 > t0 else 0.0
               for (b0, t0), (b1, t1) in zip(self.prev, now)]
        self.prev = now
        load = read('/proc/loadavg', '0 0 0').split()[:3]
        status = {
            'host': self.host, 'stamp': time.time(),
            'uptime': int(float((read('/proc/uptime', '0') or '0').split()[0])),
            'cpu': {'total': pct[0] if pct else None, 'cores': pct[1:], 'load': [float(x) for x in load]},
            'mem': meminfo(), 'temp': temps(), 'bpu': bpu(), 'yolo': self._yolo(),
            'topics': {t: r.hz() for t, r in self.rates.items()},
        }
        self.pub.publish(String(data=json.dumps(status, ensure_ascii=False)))


def main():
    rclpy.init()
    node = RdkMonitor()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    os.environ.setdefault('PYTHONUNBUFFERED', '1')
    main()
