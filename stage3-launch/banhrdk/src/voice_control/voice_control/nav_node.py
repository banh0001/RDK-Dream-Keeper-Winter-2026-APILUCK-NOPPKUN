# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""nav_node: สร้างแผนที่ (slam_toolbox) และเดินอัตโนมัติ (Nav2) สั่งจากหน้าเว็บผ่าน rosbridge

รับคำสั่ง  /nav/cmd   (std_msgs/String, JSON)
  {"op":"mode","mode":"idle|mapping|navigation","map":"<ชื่อ>"}   เปิด/ปิด SLAM หรือ Nav2 (nav_stack.launch.py)
  {"op":"save_map","name":"<ชื่อ>"}                               บันทึกแผนที่ปัจจุบันลง maps_dir
  {"op":"delete_map","name":"<ชื่อ>"}
  {"op":"goal","x":..,"y":..,"yaw":..}                            เดินไปจุดบนแผนที่ (frame map)
  {"op":"goto","name":"<จุดที่บันทึก>"}
  {"op":"goto_object","target":"bottle"} | {"op":"goto_object","id":3}
                                                                  ไปยืนข้างวัตถุที่ object_memory_node จำไว้ แล้วให้
                                                                  behavior_node (find) เข้าหาด้วยกล้องต่อ
  {"op":"cancel"}                                                 ยกเลิกเป้าหมาย (/voice/stop ก็ยกเลิกด้วย)
  {"op":"initial_pose","x":..,"y":..,"yaw":..}                    บอก AMCL ว่าหุ่นอยู่ตรงไหน
  {"op":"save_waypoint","name":"<ชื่อ>"[,"x","y","yaw"]}          ไม่ใส่ x,y = ตำแหน่งหุ่นตอนนี้
  {"op":"delete_waypoint","name":"<ชื่อ>"}

ส่งออก
  /nav/state  (String JSON, transient_local) โหมด, สถานะ stack, แผนที่, จุด, เป้าหมาย/ความคืบหน้า
  /nav/odom_in_map (geometry_msgs/PoseStamped) = transform map->odom (10 Hz) ให้หน้าเว็บวางหุ่นบนแผนที่
  /initialpose
แผนที่ (.yaml/.pgm) และจุด (<ชื่อ>.waypoints.json) อยู่ใน maps_dir (ค่าเริ่มต้น ~/maps)
"""
import json
import math
import os
import re
import shutil
import signal
import subprocess
import threading
import time

import rclpy
from action_msgs.msg import GoalStatus
from geometry_msgs.msg import PoseStamped, PoseWithCovarianceStamped
from nav2_msgs.action import NavigateToPose
from nav_msgs.msg import OccupancyGrid
from rclpy.action import ActionClient
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.duration import Duration
from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rclpy.signals import SignalHandlerOptions
from rclpy.time import Time
from std_msgs.msg import Empty, String
from std_srvs.srv import Trigger
from tf2_ros import Buffer, TransformException, TransformListener

from .object_memory import approach_poses, best_match

NAME_RE = re.compile(r'^[\w฀-๿\- ]{1,40}$')
MODES = ('idle', 'mapping', 'navigation')
# กันค้าง: nav_node ตายแบบไม่ได้ปิด stack -> รอบหน้าปิดให้
# แยกไฟล์ตาม ROS_DOMAIN_ID: sim (domain 77) ต้องไม่ไปปิด Nav2 ของหุ่นจริง (domain 0) บนเครื่องเดียวกัน
_DOMAIN = os.environ.get('ROS_DOMAIN_ID', '0').strip() or '0'
PGID_FILE = os.path.expanduser('~/.ros/nav_stack.pgid' if _DOMAIN == '0' else f'~/.ros/nav_stack.domain{_DOMAIN}.pgid')
GOAL_STATUS = {GoalStatus.STATUS_SUCCEEDED: 'succeeded', GoalStatus.STATUS_ABORTED: 'aborted',
               GoalStatus.STATUS_CANCELED: 'canceled'}


def yaw_to_quat(yaw):
    return 0.0, 0.0, math.sin(yaw / 2), math.cos(yaw / 2)


def quat_to_yaw(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))


def clean_name(name):
    name = str(name or '').strip()
    if not NAME_RE.match(name):
        raise ValueError('ชื่อใช้ได้เฉพาะตัวอักษร ตัวเลข ไทย - _ และเว้นวรรค (ไม่เกิน 40 ตัว)')
    return name


class NavManager(Node):
    def __init__(self):
        super().__init__('nav_node')
        p = self.declare_parameter
        p('maps_dir', '~/maps')
        p('default_map', '')            # ชื่อแผนที่ที่เลือกไว้ตอนเริ่ม (ว่าง = ล่าสุด)
        p('seed_map', '')               # ไฟล์ .yaml ที่คัดลอกเข้า maps_dir ถ้ายังว่าง (ว่าง = lulugang mymap)
        p('nav_params', '')
        p('slam_params', '')
        p('cmd_vel_out', '/cmd_vel_auto')
        p('map_frame', 'map')
        p('odom_frame', 'odom')
        p('base_frame', 'base_footprint')
        p('auto_initial_pose', True)    # เปิดโหมดนำทาง -> ใช้ตำแหน่งล่าสุดบนแผนที่นั้นเป็นจุดเริ่ม AMCL
        p('stop_timeout', 6.0)
        p('object_approach_dist', 0.7)   # m ระยะยืนห่างวัตถุ
        p('refine_with_find', True)      # ถึงแล้วให้ behavior find เข้าใกล้ด้วยกล้องต่อ
        p('start_timeout', 45.0)        # Nav2 ยังไม่ active -> เปิดใหม่ 1 ครั้ง (DDS บางทีค้างตอน lifecycle)
        gp = lambda n: self.get_parameter(n).value  # noqa: E731
        self.maps_dir = os.path.expanduser(gp('maps_dir'))
        os.makedirs(self.maps_dir, exist_ok=True)
        self.nav_params, self.slam_params = gp('nav_params'), gp('slam_params')
        self.cmd_vel_out = gp('cmd_vel_out')
        self.map_frame, self.odom_frame, self.base_frame = gp('map_frame'), gp('odom_frame'), gp('base_frame')
        self.auto_initial_pose = gp('auto_initial_pose')
        self.stop_timeout = gp('stop_timeout')
        self.start_timeout = gp('start_timeout')
        self.sim_time = self.get_parameter('use_sim_time').value
        self._seed(gp('seed_map'))
        self._kill_stale()

        self.lock = threading.RLock()
        self.mode = 'idle'
        self.stack = 'off'              # off | starting | ready | stopping | error | external
        self.stack_note = ''
        self.proc = None
        self.proc_log = None
        self.started_at = 0.0
        self.map_name = gp('default_map') or self._latest_map()
        self.busy = ''                  # งานที่กำลังทำ (เช่น บันทึกแผนที่)
        self.goal = None                # {"x","y","yaw","name"}
        self.goal_handle = None
        self.goal_state = 'idle'        # idle | sending | active | succeeded | aborted | canceled | rejected
        self.feedback = {}
        self.message = ''
        self.robot = None               # (x, y, yaw) บน map
        self.pending_initial = None
        self.last_pose_save = 0.0
        self.draft_wp = {}              # จุดที่บันทึกระหว่างสร้างแผนที่ใหม่ (ยังไม่มีไฟล์) -> เขียนตอน save_map
        self.session_map = ''           # แผนที่ที่บันทึกจาก SLAM รอบนี้ (frame เดียวกัน -> จำตำแหน่งหุ่นได้)
        self.start_retries = 0

        cb = ReentrantCallbackGroup()
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                             reliability=ReliabilityPolicy.RELIABLE)
        self.state_pub = self.create_publisher(String, '/nav/state', latched)
        self.odom_in_map_pub = self.create_publisher(PoseStamped, '/nav/odom_in_map', 10)
        self.init_pub = self.create_publisher(PoseWithCovarianceStamped, '/initialpose', 10)
        self.reply_pub = self.create_publisher(String, '/voice/reply', 10)
        self.intent_pub = self.create_publisher(String, '/voice/intent', 10)
        self.objects = []
        self.grid = None
        self.create_subscription(String, '/objects/state', self._on_objects, 10, callback_group=cb)
        self.create_subscription(OccupancyGrid, '/map', self._on_map, latched, callback_group=cb)
        self.create_subscription(String, '/nav/cmd', self._on_cmd, 10, callback_group=cb)
        self.create_subscription(Empty, '/voice/stop', lambda _m: self.cancel_goal('stop'), 10, callback_group=cb)
        self.nav = ActionClient(self, NavigateToPose, 'navigate_to_pose', callback_group=cb)
        # Nav2 พร้อมจริง = lifecycle_manager_navigation ปลุกทุก node แล้ว (action server มีตั้งแต่ configure)
        self.active_cli = self.create_client(Trigger, '/lifecycle_manager_navigation/is_active', callback_group=cb)
        self.loc_cli = self.create_client(Trigger, '/lifecycle_manager_localization/is_active', callback_group=cb)
        self.active, self.active_futs = {}, {}
        self.tf = Buffer(cache_time=Duration(seconds=10))
        self.tf_listener = TransformListener(self.tf, self, spin_thread=False)

        self.create_timer(0.1, self._tick_tf, callback_group=cb)
        self.create_timer(0.5, self._tick_state, callback_group=cb)
        self._last_state = ''
        self.get_logger().info(f'nav_node: maps_dir={self.maps_dir} map={self.map_name or "-"} '
                               f'cmd_vel_out={self.cmd_vel_out}')

    # ------------------------------------------------------------ แผนที่ในดิสก์
    def _path(self, name, ext='.yaml'):
        return os.path.join(self.maps_dir, clean_name(name) + ext)

    def _seed(self, seed):
        if self._maps():
            return
        if not seed:
            try:
                from ament_index_python.packages import get_package_share_directory
                seed = os.path.join(get_package_share_directory('lulugang_navigation'), 'maps', 'mymap.yaml')
            except Exception:
                return
        seed = os.path.expanduser(seed)
        if not os.path.isfile(seed):
            return
        try:
            self._copy_map(seed, os.path.splitext(os.path.basename(seed))[0])
            self.get_logger().info(f'คัดลอกแผนที่เริ่มต้น {seed} -> {self.maps_dir}')
        except (OSError, ValueError) as e:
            self.get_logger().warning(f'คัดลอกแผนที่ {seed} ไม่ได้: {e}')

    def _copy_map(self, src_yaml, name):
        import yaml
        with open(src_yaml, encoding='utf-8') as f:
            data = yaml.safe_load(f)
        img = data['image']
        img_src = img if os.path.isabs(img) else os.path.join(os.path.dirname(src_yaml), img)
        ext = os.path.splitext(img_src)[1] or '.pgm'
        shutil.copyfile(img_src, self._path(name, ext))
        data['image'] = clean_name(name) + ext
        with open(self._path(name), 'w', encoding='utf-8') as f:
            yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)

    def _maps(self):
        try:
            files = os.listdir(self.maps_dir)
        except OSError:
            return []
        out = []
        for f in files:
            if f.endswith('.yaml') and not f.endswith('.waypoints.yaml'):
                path = os.path.join(self.maps_dir, f)
                out.append({'name': f[:-5], 'mtime': os.path.getmtime(path)})
        return sorted(out, key=lambda m: -m['mtime'])

    def _latest_map(self):
        maps = self._maps()
        return maps[0]['name'] if maps else ''

    def _wp_file(self, name=None):
        name = name or self.map_name
        return self._path(name, '.waypoints.json') if name else None

    def _load_wp(self, name=None):
        path = self._wp_file(name)
        if not path or not os.path.isfile(path):
            return {}
        try:
            with open(path, encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _save_wp(self, data, name=None):
        path = self._wp_file(name)
        if not path:
            raise ValueError('ยังไม่ได้เลือกแผนที่')
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)

    # ------------------------------------------------------------ คำสั่ง
    def _on_cmd(self, msg):
        cmd = {}
        try:
            cmd = json.loads(msg.data)
            op = cmd.get('op')
            handler = {
                'mode': lambda: self.set_mode(cmd.get('mode'), cmd.get('map')),
                'save_map': lambda: self.save_map(cmd.get('name')),
                'delete_map': lambda: self.delete_map(cmd.get('name')),
                'goal': lambda: self.send_goal(float(cmd['x']), float(cmd['y']), float(cmd.get('yaw', 0.0))),
                'goto': lambda: self.goto(cmd.get('name')),
                'goto_object': lambda: self.goto_object(cmd.get('target'), cmd.get('id')),
                'cancel': lambda: self.cancel_goal('user'),
                'initial_pose': lambda: self.set_initial_pose(float(cmd['x']), float(cmd['y']),
                                                              float(cmd.get('yaw', 0.0))),
                'save_waypoint': lambda: self.save_waypoint(cmd.get('name'), cmd.get('x'), cmd.get('y'),
                                                            cmd.get('yaw')),
                'delete_waypoint': lambda: self.delete_waypoint(cmd.get('name')),
                'refresh': lambda: None,
            }.get(op)
            if handler is None:
                raise ValueError(f'ไม่รู้จักคำสั่ง {op!r}')
            handler()
        except (ValueError, KeyError, TypeError, OSError) as e:
            self.note(f'⚠ {e}')
            if isinstance(cmd, dict) and str(cmd.get('op', '')).startswith('goto'):
                self.say(f'ขอโทษครับ {e}')   # คำสั่งเสียง "ไปหา..." ต้องได้ยินว่าไปไม่ได้
            self.get_logger().warning(f'/nav/cmd {msg.data!r}: {e}')
        self.publish_state(force=True)

    def note(self, text):
        self.message = text
        self.publish_state(force=True)

    def say(self, text):
        self.reply_pub.publish(String(data=text))

    # ------------------------------------------------------------ โหมด
    def set_mode(self, mode, map_name=None):
        if mode not in MODES:
            raise ValueError(f'โหมดต้องเป็น {"/".join(MODES)}')
        if map_name:
            map_name = clean_name(map_name)
            if not os.path.isfile(self._path(map_name)):
                raise ValueError(f'ไม่พบแผนที่ "{map_name}"')
        if mode == 'navigation' and not (map_name or self.map_name):
            raise ValueError('ยังไม่มีแผนที่ — สร้างแผนที่ก่อน')
        with self.lock:
            if self.busy:
                raise ValueError(f'กำลัง{self.busy}อยู่ รอสักครู่')
            if mode == self.mode and (mode != 'navigation' or not map_name or map_name == self.map_name) \
                    and self.stack in ('starting', 'ready'):
                return
            self.busy = 'เปลี่ยนโหมด'
        threading.Thread(target=self._switch, args=(mode, map_name), daemon=True).start()

    def _switch(self, mode, map_name):
        try:
            self.cancel_goal('mode')
            self._remember_pose()
            self._stop_stack()
            with self.lock:
                if map_name:
                    self.map_name = map_name
                self.mode = mode
                self.robot = None
                if mode == 'mapping':
                    self.draft_wp = {}
                    self.session_map = ''
                self.start_retries = 0
            if mode == 'idle':
                self.note('ปิด SLAM/Nav2 แล้ว')
                return
            self._start_stack(mode)
        except Exception as e:  # noqa: BLE001  ห้าม thread ตายเงียบ
            with self.lock:
                self.stack, self.stack_note = 'error', str(e)
            self.get_logger().error(f'เปลี่ยนโหมดไม่ได้: {e}')
            self.note(f'⚠ {e}')
        finally:
            with self.lock:
                self.busy = ''
            self.publish_state(force=True)

    def _restart(self):
        try:
            self._remember_pose()
            self._stop_stack()
            self._start_stack(self.mode)
        except Exception as e:  # noqa: BLE001
            with self.lock:
                self.stack, self.stack_note = 'error', str(e)
        finally:
            with self.lock:
                self.busy = ''
            self.publish_state(force=True)

    def _start_stack(self, mode):
        args = ['ros2', 'launch', 'voice_control', 'nav_stack.launch.py',
                f'mode:={"slam" if mode == "mapping" else "nav"}',
                f'use_sim_time:={"true" if self.sim_time else "false"}',
                f'cmd_vel_out:={self.cmd_vel_out}']
        if mode == 'navigation':
            args.append(f'map:={self._path(self.map_name)}')
        if self.nav_params:
            args.append(f'nav_params:={self.nav_params}')
        if self.slam_params:
            args.append(f'slam_params:={self.slam_params}')
        log_dir = os.path.expanduser('~/.ros/log')
        os.makedirs(log_dir, exist_ok=True)
        log_path = os.path.join(log_dir, f'nav_stack_{mode}.log')
        self.proc_log = open(log_path, 'w', encoding='utf-8')  # noqa: SIM115  ปิดตอน stop
        self.get_logger().info(f'เริ่ม {" ".join(args)}  (log: {log_path})')
        with self.lock:
            self.proc = subprocess.Popen(args, stdout=self.proc_log, stderr=subprocess.STDOUT,
                                         stdin=subprocess.DEVNULL, start_new_session=True)
            self.stack, self.stack_note, self.started_at = 'starting', f'log: {log_path}', time.monotonic()
            self.active, self.active_futs = {}, {}
        try:
            with open(PGID_FILE, 'w') as f:
                f.write(str(self.proc.pid))
        except OSError:
            pass
        with self.lock:
            if mode == 'navigation' and self.auto_initial_pose:
                last = self._load_wp().get('_last')
                self.pending_initial = (last['x'], last['y'], last['yaw']) if last else None
        self.note('กำลังเริ่ม ' + ('SLAM + Nav2' if mode == 'mapping' else f'Nav2 · แผนที่ {self.map_name}'))

    def _stop_stack(self):
        with self.lock:
            proc, self.proc = self.proc, None
            if proc is None:
                self.stack = 'off'
                return
            self.stack = 'stopping'
        self.publish_state(force=True)
        try:
            pgid = os.getpgid(proc.pid)
        except ProcessLookupError:
            pgid = None
        for sig, wait in ((signal.SIGINT, self.stop_timeout), (signal.SIGTERM, 3.0), (signal.SIGKILL, 2.0)):
            if proc.poll() is not None or pgid is None:
                break
            try:
                os.killpg(pgid, sig)
            except ProcessLookupError:
                break
            try:
                proc.wait(wait)
            except subprocess.TimeoutExpired:
                self.get_logger().warning(f'nav_stack ยังไม่ปิดหลัง {sig.name}')
        if pgid is not None:   # ลูกหลานที่ค้าง (ros2 launch ตายก่อนลูก)
            try:
                os.killpg(pgid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if self.proc_log:
            self.proc_log.close()
            self.proc_log = None
        try:
            os.remove(PGID_FILE)
        except OSError:
            pass
        with self.lock:
            self.stack = 'off'

    def shutdown(self):
        self._remember_pose()
        self._stop_stack()

    def _kill_stale(self):
        try:
            with open(PGID_FILE) as f:
                pgid = int(f.read().strip())
        except (OSError, ValueError):
            return
        try:
            with open(f'/proc/{pgid}/cmdline', 'rb') as f:
                alive = b'nav_stack.launch.py' in f.read()
        except OSError:
            alive = False
        if alive:
            self.get_logger().warning(f'พบ nav_stack ค้างจากครั้งก่อน (pgid {pgid}) -> ปิด')
            for sig in (signal.SIGINT, signal.SIGKILL):
                try:
                    os.killpg(pgid, sig)
                except ProcessLookupError:
                    break
                time.sleep(3)
        try:
            os.remove(PGID_FILE)
        except OSError:
            pass

    # ------------------------------------------------------------ บันทึกแผนที่
    def save_map(self, name):
        name = clean_name(name)
        with self.lock:
            if self.mode != 'mapping' or self.stack != 'ready':
                raise ValueError('บันทึกได้เฉพาะตอนกำลังสร้างแผนที่ (SLAM พร้อมแล้ว)')
            if self.busy:
                raise ValueError(f'กำลัง{self.busy}อยู่')
            self.busy = 'บันทึกแผนที่'
        threading.Thread(target=self._save_map, args=(name,), daemon=True).start()

    def _save_map(self, name):
        try:
            base = os.path.join(self.maps_dir, name)
            r = subprocess.run(['ros2', 'run', 'nav2_map_server', 'map_saver_cli', '-f', base,
                                '--ros-args', '-p', 'save_map_timeout:=10.0',
                                '-p', f'use_sim_time:={"true" if self.sim_time else "false"}'],
                               capture_output=True, text=True, timeout=40)
            if r.returncode != 0 or not os.path.isfile(base + '.yaml'):
                tail = (r.stderr or r.stdout).strip().splitlines()[-3:]
                raise RuntimeError('map_saver ล้มเหลว: ' + ' | '.join(tail))
            self._serialize_posegraph(base)
            with self.lock:
                self.map_name = name
                self.session_map = name
                draft = dict(self.draft_wp)
            if draft:   # จุดที่บันทึกระหว่างสร้างแผนที่ ใช้พิกัดของแผนที่นี้
                wp = self._load_wp(name)
                wp.update(draft)
                self._save_wp(wp, name)
            self.note(f'✓ บันทึกแผนที่ "{name}" แล้ว')
            self.say(f'บันทึกแผนที่ {name} แล้วครับ')
        except Exception as e:  # noqa: BLE001
            self.get_logger().error(f'บันทึกแผนที่ไม่ได้: {e}')
            self.note(f'⚠ บันทึกแผนที่ไม่ได้: {e}')
        finally:
            with self.lock:
                self.busy = ''
            self.publish_state(force=True)

    def _serialize_posegraph(self, base):
        """เก็บ pose graph ของ slam_toolbox ไว้ด้วย (ใช้ต่อแผนที่ภายหลังได้) — ไม่มีก็ข้าม"""
        try:
            from slam_toolbox.srv import SerializePoseGraph
        except ImportError:
            return
        cli = self.create_client(SerializePoseGraph, '/slam_toolbox/serialize_map')
        try:
            if not cli.wait_for_service(timeout_sec=1.0):
                return
            fut = cli.call_async(SerializePoseGraph.Request(filename=base))
            t0 = time.monotonic()
            while not fut.done() and time.monotonic() - t0 < 10:
                time.sleep(0.05)
        finally:
            self.destroy_client(cli)

    def delete_map(self, name):
        name = clean_name(name)
        with self.lock:
            if name == self.map_name and self.mode == 'navigation' and self.stack != 'off':
                raise ValueError('กำลังใช้แผนที่นี้อยู่ ปิดโหมดนำทางก่อน')
        removed = 0
        for f in os.listdir(self.maps_dir):
            stem, _, ext = f.partition('.')
            if stem == name and ext in ('yaml', 'pgm', 'png', 'waypoints.json', 'posegraph', 'data'):
                os.remove(os.path.join(self.maps_dir, f))
                removed += 1
        if not removed:
            raise ValueError(f'ไม่พบแผนที่ "{name}"')
        with self.lock:
            if self.map_name == name:
                self.map_name = self._latest_map()
        self.note(f'ลบแผนที่ "{name}" แล้ว')

    # ------------------------------------------------------------ เป้าหมาย
    def _require_nav(self):
        if self.stack not in ('ready', 'external'):
            raise ValueError('Nav2 ยังไม่พร้อม — เลือกโหมด "สร้างแผนที่" หรือ "นำทาง" ก่อน')

    def goto(self, name):
        name = clean_name(name)
        wp = self._current_wp().get(name)
        if not wp:
            raise ValueError(f'ไม่มีจุด "{name}" บนแผนที่ {self.map_name}')
        self.send_goal(wp['x'], wp['y'], wp['yaw'], name)

    # ------------------------------------------------------------ ไปหาวัตถุที่จำไว้
    def _on_objects(self, msg):
        try:
            self.objects = json.loads(msg.data).get('objects', [])
        except ValueError:
            pass

    def _on_map(self, msg):
        self.grid = msg

    def _free(self, x, y, radius=0.22):
        """None = มีสิ่งกีดขวาง/นอกแผนที่, ไม่งั้นคืนสัดส่วนพื้นที่ที่สแกนแล้ว (0..1) — ไม่มีแผนที่ = 1"""
        g = self.grid
        if g is None:
            return 1.0
        info = g.info
        res, ox, oy = info.resolution, info.origin.position.x, info.origin.position.y
        cx, cy = int((x - ox) / res), int((y - oy) / res)
        n = int(radius / res) + 1
        known = total = 0
        for j in range(cy - n, cy + n + 1):
            for i in range(cx - n, cx + n + 1):
                if (i - cx) ** 2 + (j - cy) ** 2 > n * n:
                    continue
                if not (0 <= i < info.width and 0 <= j < info.height):
                    return None
                v = g.data[j * info.width + i]
                total += 1
                if v > 50:
                    return None
                known += v >= 0
        return known / max(total, 1)

    def goto_object(self, target=None, obj_id=None):
        self._require_nav()
        robot = self.robot
        if obj_id is not None:
            obj = next((o for o in self.objects if o.get('id') == obj_id), None)
        else:
            obj = best_match(self.objects, str(target or ''), robot[:2] if robot else None)
        if obj is None:
            raise ValueError(f'ยังไม่เคยเห็น {target or obj_id} บนแผนที่นี้')
        dist = self.get_parameter('object_approach_dist').value
        near = robot[:2] if robot else None
        cands = approach_poses((obj['x'], obj['y']), near, dist) + approach_poses((obj['x'], obj['y']), near, dist + 0.3)
        scored = [(p, self._free(p[0], p[1])) for p in cands]
        # จุดที่สแกนแล้วเป็นส่วนใหญ่ก่อน ถ้าไม่มีค่อยใช้จุดที่ยังไม่รู้แต่ไม่มีสิ่งกีดขวาง (Nav2 วางทางผ่านที่ไม่รู้ได้)
        pose = next((p for p, f in scored if f is not None and f >= 0.5), None) or \
            next((p for p, f in scored if f is not None), None)
        if pose is None:
            raise ValueError(f'หาที่ยืนข้าง{obj["th"]}ไม่ได้ (รอบๆ มีสิ่งกีดขวางหรือยังไม่อยู่ในแผนที่)')
        self.send_goal(pose[0], pose[1], pose[2], obj['th'], obj_target=obj['cls'])

    def send_goal(self, x, y, yaw, name='', obj_target=None):
        if not all(map(math.isfinite, (x, y, yaw))):
            raise ValueError('พิกัดไม่ถูกต้อง')
        self._require_nav()
        if not self.nav.server_is_ready():
            raise ValueError('ยังไม่พบ action navigate_to_pose')
        self.cancel_goal('replace', quiet=True)
        goal = NavigateToPose.Goal()
        goal.pose.header.frame_id = self.map_frame
        goal.pose.header.stamp = self.get_clock().now().to_msg()
        goal.pose.pose.position.x, goal.pose.pose.position.y = x, y
        q = yaw_to_quat(yaw)
        o = goal.pose.pose.orientation
        o.x, o.y, o.z, o.w = q
        with self.lock:
            self.goal = {'x': x, 'y': y, 'yaw': yaw, 'name': name, 'object': obj_target}
            self.goal_state, self.feedback, self.goal_handle = 'sending', {}, None
        self.note(f'ไป{" " + name if name else "ที่"} ({x:.2f}, {y:.2f})')
        fut = self.nav.send_goal_async(goal, feedback_callback=self._on_feedback)
        fut.add_done_callback(self._on_goal_response)

    def _on_goal_response(self, fut):
        handle = fut.result()
        with self.lock:
            if not handle.accepted:
                self.goal_state = 'rejected'
                self.message = '⚠ Nav2 ไม่รับเป้าหมาย'
            else:
                self.goal_handle, self.goal_state = handle, 'active'
        if handle.accepted:
            handle.get_result_async().add_done_callback(lambda f, h=handle: self._on_result(h, f))
        self.publish_state(force=True)

    def _on_feedback(self, fb):
        f = fb.feedback
        eta = f.estimated_time_remaining
        with self.lock:
            self.feedback = {'dist': round(f.distance_remaining, 2),
                             'eta': round(eta.sec + eta.nanosec * 1e-9, 1),
                             'recoveries': f.number_of_recoveries,
                             'time': f.navigation_time.sec}

    def _on_result(self, handle, fut):
        status = fut.result().status
        with self.lock:
            if handle is not self.goal_handle:
                return
            self.goal_handle = None
            self.goal_state = GOAL_STATUS.get(status, f'status {status}')
            name = (self.goal or {}).get('name', '')
            obj = (self.goal or {}).get('object')
        if self.goal_state == 'succeeded' and obj and self.get_parameter('refine_with_find').value:
            # ถึงข้างวัตถุแล้ว: ให้ behavior_node มองหาและเข้าใกล้ด้วยกล้อง (ตำแหน่งที่จำคลาดได้)
            self.note(f'✓ ถึงแถว{name}แล้ว กำลังมองหาด้วยกล้อง')
            self.intent_pub.publish(String(data=json.dumps(
                {'action': 'find', 'target': obj, 'source': 'nav', 'label': f'หา{name}', 'text': ''},
                ensure_ascii=False)))
        elif self.goal_state == 'succeeded':
            self.note(f'✓ ถึง{name or "เป้าหมาย"}แล้ว')
            self.say(f'ถึง{name or "เป้าหมาย"}แล้วครับ')
        elif self.goal_state == 'aborted':
            self.note('⚠ ไปไม่ถึง (Nav2 ยกเลิก — ทางตันหรือหาตำแหน่งไม่เจอ)')
            self.say('ไปไม่ถึงครับ')
        self.publish_state(force=True)

    def cancel_goal(self, why, quiet=False):
        with self.lock:
            handle, self.goal_handle = self.goal_handle, None
            if handle is None and self.goal_state not in ('sending', 'active'):
                return
            self.goal_state = 'canceled'
        if handle is not None:
            handle.cancel_goal_async()
        if not quiet:
            self.note('■ ยกเลิกเป้าหมายแล้ว' if why != 'stop' else '■ หยุด — ยกเลิกเป้าหมาย')

    # ------------------------------------------------------------ ตำแหน่ง
    def set_initial_pose(self, x, y, yaw):
        if not all(map(math.isfinite, (x, y, yaw))):
            raise ValueError('พิกัดไม่ถูกต้อง')
        if not ((self.mode == 'navigation' and self.stack in ('starting', 'ready')) or self.stack == 'external'):
            raise ValueError('ตั้งตำแหน่งได้เฉพาะโหมดนำทาง (AMCL) — โหมดสร้างแผนที่ SLAM หาเอง')
        self._publish_initial(x, y, yaw)
        self.note(f'ตั้งตำแหน่งหุ่น ({x:.2f}, {y:.2f}, {math.degrees(yaw):.0f}°)')

    def _publish_initial(self, x, y, yaw):
        m = PoseWithCovarianceStamped()
        m.header.frame_id = self.map_frame
        m.header.stamp = self.get_clock().now().to_msg()
        m.pose.pose.position.x, m.pose.pose.position.y = x, y
        o = m.pose.pose.orientation
        o.x, o.y, o.z, o.w = yaw_to_quat(yaw)
        cov = [0.0] * 36
        cov[0] = cov[7] = 0.25 ** 2
        cov[35] = math.radians(12) ** 2
        m.pose.covariance = cov
        self.init_pub.publish(m)

    def save_waypoint(self, name, x=None, y=None, yaw=None):
        name = clean_name(name)
        if name.startswith('_'):
            raise ValueError('ชื่อห้ามขึ้นต้นด้วย _')
        if self.mode != 'mapping' and not self.map_name:
            raise ValueError('ยังไม่มีแผนที่')
        if x is None or y is None:
            if self.robot is None:
                raise ValueError('ยังไม่รู้ตำแหน่งหุ่นบนแผนที่')
            x, y, yaw = self.robot
        pt = {'x': round(float(x), 3), 'y': round(float(y), 3), 'yaw': round(float(yaw or 0.0), 3)}
        if self.mode == 'mapping':
            self.draft_wp[name] = pt
            self.note(f'จำจุด "{name}" แล้ว (จะบันทึกพร้อมแผนที่)')
            return
        wp = self._load_wp()
        wp[name] = pt
        self._save_wp(wp)
        self.note(f'บันทึกจุด "{name}" แล้ว')

    def delete_waypoint(self, name):
        name = clean_name(name)
        if self.mode == 'mapping':
            if self.draft_wp.pop(name, None) is None:
                raise ValueError(f'ไม่มีจุด "{name}"')
            self.note(f'ลบจุด "{name}" แล้ว')
            return
        wp = self._load_wp()
        if wp.pop(name, None) is None:
            raise ValueError(f'ไม่มีจุด "{name}"')
        self._save_wp(wp)
        self.note(f'ลบจุด "{name}" แล้ว')

    def _current_wp(self):
        if self.mode == 'mapping':
            return dict(self.draft_wp)
        return {k: v for k, v in self._load_wp().items() if not k.startswith('_')}

    def _remember_pose(self):
        """จำตำแหน่งล่าสุดบนแผนที่ (ใช้เป็นจุดเริ่ม AMCL ครั้งต่อไป)"""
        with self.lock:
            robot, name = self.robot, self.map_name
            same_frame = self.mode == 'navigation' or (self.mode == 'mapping' and name == self.session_map)
            if robot is None or not name or not same_frame or self.stack != 'ready':
                return
        try:
            wp = self._load_wp(name)
            wp['_last'] = {'x': round(robot[0], 3), 'y': round(robot[1], 3), 'yaw': round(robot[2], 3)}
            self._save_wp(wp, name)
        except (OSError, ValueError) as e:
            self.get_logger().warning(f'จำตำแหน่งล่าสุดไม่ได้: {e}')

    # ------------------------------------------------------------ timers
    def _tick_tf(self):
        try:
            mo = self.tf.lookup_transform(self.map_frame, self.odom_frame, Time())
            mb = self.tf.lookup_transform(self.map_frame, self.base_frame, Time())
        except TransformException:
            with self.lock:
                self.robot = None
            return
        ps = PoseStamped()
        ps.header = mo.header
        t, r = mo.transform.translation, mo.transform.rotation
        ps.pose.position.x, ps.pose.position.y, ps.pose.position.z = t.x, t.y, t.z
        ps.pose.orientation = r
        self.odom_in_map_pub.publish(ps)
        bt = mb.transform
        with self.lock:
            self.robot = (bt.translation.x, bt.translation.y, quat_to_yaw(bt.rotation))

    def _poll_active(self, key, cli):
        """ถาม is_active แบบไม่รอ: ผลจะเก็บใน self.active[key] รอบถัดไป"""
        fut, t0 = self.active_futs.get(key, (None, 0.0))
        if fut is not None and not fut.done() and time.monotonic() - t0 > 3.0:
            cli.remove_pending_request(fut)    # ถามตัวเก่าที่ถูกปิดไปแล้ว (เปิด Nav2 ใหม่) -> ไม่มีวันตอบ: ถามใหม่
            fut = None
            self.active_futs.pop(key, None)
        if fut is None:
            if cli.service_is_ready():
                self.active_futs[key] = (cli.call_async(Trigger.Request()), time.monotonic())
        elif fut.done():
            self.active_futs.pop(key)
            res = fut.result()
            self.active[key] = bool(res and res.success)

    def _tick_state(self):
        with self.lock:
            proc = self.proc
            if proc is not None and proc.poll() is not None:   # launch ตายเอง
                self.proc = None
                self.stack = 'error'
                self.stack_note = f'nav_stack หยุดเอง (exit {proc.returncode}) — ดู ~/.ros/log/nav_stack_{self.mode}.log'
                self.message = '⚠ ' + self.stack_note
                self.get_logger().error(self.stack_note)
            ready = self.nav.server_is_ready()
            if self.stack == 'starting':
                # พร้อมจริง = lifecycle_manager_navigation บอกว่า active (action server มีตั้งแต่ configure)
                self._poll_active('nav', self.active_cli)
                if self.mode == 'navigation':
                    self._poll_active('loc', self.loc_cli)
                ready = ready and self.active.get('nav', False)
                if self.mode == 'navigation' and not ready and self.robot is None \
                        and self.pending_initial is None and time.monotonic() - self.started_at > 6:
                    self.message = 'รอตำแหน่งเริ่มต้น — กด "ตั้งตำแหน่งหุ่น" แล้วคลิกตรงที่หุ่นอยู่บนแผนที่'
                if ready:
                    self.stack = 'ready'
                    self.message = 'พร้อมแล้ว · กด "ตั้งเป้าหมาย" แล้วคลิกที่พื้น' if self.mode == 'mapping' \
                        else 'พร้อมแล้ว · ตรวจตำแหน่งหุ่นบนแผนที่ (ไม่ตรง -> "ตั้งตำแหน่งหุ่น")'
                elif time.monotonic() - self.started_at > self.start_timeout and not self.busy \
                        and self.start_retries < 1 and (self.mode == 'mapping' or self.robot is not None
                                                        or not self.active.get('loc', False)):
                    # โหมดนำทางที่ยังไม่มีตำแหน่ง = รอผู้ใช้ตั้งตำแหน่ง (ไม่ใช่ค้าง) เว้นแต่ map_server/AMCL ยังไม่ขึ้น
                    # lifecycle ค้าง (เช่น "failed to send response to change_state") -> เปิดใหม่ครั้งเดียว
                    self.start_retries += 1
                    self.busy = 'เปิด Nav2 ใหม่'
                    self.message = 'Nav2 ไม่พร้อมใน %.0f s — กำลังเปิดใหม่' % self.start_timeout
                    self.get_logger().warning(self.message)
                    threading.Thread(target=self._restart, daemon=True).start()
                elif time.monotonic() - self.started_at > self.start_timeout:
                    self.stack_note = 'Nav2 ยังไม่พร้อม — ตรวจ /scan, /odom, TF และ ' + \
                        f'~/.ros/log/nav_stack_{self.mode}.log'
            elif self.stack == 'off' and self.mode == 'idle' and ready:
                self.stack = 'external'   # มีคนรัน Nav2 เองอยู่แล้ว (เช่น lulugang navigation.launch.py)
            elif self.stack == 'external' and not ready:
                self.stack = 'off'
            pending = self.pending_initial if self.stack in ('starting', 'ready') else None
        # AMCL พร้อมรับ /initialpose -> ส่งตำแหน่งล่าสุดให้
        if pending and self.count_subscribers('/initialpose') > 0 and time.monotonic() - self.started_at > 3:
            self._publish_initial(*pending)
            with self.lock:
                self.pending_initial = None
            self.note(f'ใช้ตำแหน่งล่าสุดบนแผนที่เป็นจุดเริ่ม ({pending[0]:.2f}, {pending[1]:.2f})')
        if time.monotonic() - self.last_pose_save > 10:
            self.last_pose_save = time.monotonic()
            self._remember_pose()
        self.publish_state()

    def publish_state(self, force=False):
        if not rclpy.ok():
            return
        with self.lock:
            wp = self._current_wp()
            state = {
                'mode': self.mode, 'stack': self.stack, 'stack_note': self.stack_note, 'busy': self.busy,
                'map': self.map_name, 'maps': [m['name'] for m in self._maps()], 'session_map': self.session_map,
                'waypoints': wp,
                'goal': self.goal if self.goal_state in ('sending', 'active') else None,
                'goal_state': self.goal_state, 'feedback': self.feedback,
                'robot': [round(v, 3) for v in self.robot] if self.robot else None,
                'message': self.message, 'frame': self.map_frame,
            }
        data = json.dumps(state, ensure_ascii=False, sort_keys=True)
        if force or data != self._last_state:
            self._last_state = data
            self.state_pub.publish(String(data=data))


def main():
    # จัดการสัญญาณเอง: ต้องปิด SLAM/Nav2 (คนละ process group) ก่อน rclpy ปิด ไม่งั้นค้าง
    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    node = NavManager()
    ex = MultiThreadedExecutor(num_threads=4)
    ex.add_node(node)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    spin = threading.Thread(target=ex.spin, daemon=True)
    spin.start()
    try:
        while not stop.wait(0.5) and spin.is_alive():
            pass
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.get_logger().info('nav_node: กำลังปิด SLAM/Nav2…')
        node.shutdown()
        ex.shutdown(timeout_sec=1.0)
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
