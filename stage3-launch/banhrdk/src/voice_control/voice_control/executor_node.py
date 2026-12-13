# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""executor_node: /voice/intent -> cmd_vel (open-loop ตามเวลา) + /voice/status

ความปลอดภัย
- /voice/stop (std_msgs/Empty) หรือ intent "stop" -> ยกเลิกทันที + ส่ง zero twist
- คำสั่งใหม่ยกเลิกคำสั่งเก่า
- clamp ความเร็ว (max_linear, max_angular), ระยะ, มุม และเวลารวม (max_action_time)
- ส่ง zero twist เมื่อจบ, error, หรือปิด node
- publish เฉพาะตอนมี action (ตอนว่างไม่ publish เพื่อให้ twist_mux ปล่อยให้ input อื่นทำงาน)
"""
import json

import rclpy
from geometry_msgs.msg import Twist
from rclpy.executors import ExternalShutdownException
from rclpy.signals import SignalHandlerOptions
from rclpy.node import Node
from std_msgs.msg import Empty, String

from .config_utils import load_dances
from .intent_schema import BEHAVIOR_ACTIONS, IntentError, describe_intent, validate_intent
from .motion_plan import Limits, build_plan, twist_at


class ExecutorNode(Node):
    def __init__(self):
        super().__init__('executor_node')
        self.declare_parameter('cmd_vel_topic', '/cmd_vel_voice')
        self.declare_parameter('rate', 20.0)
        self.declare_parameter('max_linear', 0.3)
        self.declare_parameter('max_angular', 1.0)
        self.declare_parameter('default_linear', 0.2)
        self.declare_parameter('default_angular', 0.6)
        self.declare_parameter('max_distance', 3.0)
        self.declare_parameter('max_angle', 720.0)
        self.declare_parameter('max_action_time', 20.0)
        self.declare_parameter('zero_repeats', 3)
        self.declare_parameter('dances_file', '')
        # topic ที่จะส่ง zero twist ตรงๆ ตอนปิด node (ข้าม twist_mux ซึ่งอาจปิดไปก่อน) เช่น /cmd_vel
        self.declare_parameter('shutdown_zero_topic', '')

        gp = lambda n: self.get_parameter(n).value  # noqa: E731
        self.limits = Limits(
            max_linear=gp('max_linear'), max_angular=gp('max_angular'),
            default_linear=gp('default_linear'), default_angular=gp('default_angular'),
            max_distance=gp('max_distance'), max_angle=gp('max_angle'),
            max_action_time=gp('max_action_time'))
        self.zero_repeats = int(gp('zero_repeats'))
        self.dances = load_dances(gp('dances_file'))
        self.dance_titles = {n: d['title'] for n, d in self.dances.items()}

        self.pub_cmd = self.create_publisher(Twist, gp('cmd_vel_topic'), 10)
        self.pub_status = self.create_publisher(String, '/voice/status', 10)
        zt = gp('shutdown_zero_topic')
        self.pub_shutdown = self.create_publisher(Twist, zt, 10) if zt else None
        self.create_subscription(String, '/voice/intent', self._on_intent, 10)
        self.create_subscription(Empty, '/voice/stop', self._on_stop, 10)

        self._plan = None
        self._intent = None
        self._intent_id = None
        self._start = None
        self._last_status_pub = None
        self._status = {'state': 'idle'}
        self.create_timer(1.0 / float(gp('rate')), self._tick)
        self.create_timer(1.0, self._heartbeat)

        self.get_logger().info(
            f'executor พร้อม -> {gp("cmd_vel_topic")} '
            f'(max {self.limits.max_linear} m/s, {self.limits.max_angular} rad/s, '
            f'timeout {self.limits.max_action_time} s)')

    # ------------------------------------------------------------------
    def _now(self):
        return self.get_clock().now().nanoseconds * 1e-9

    def _publish_twist(self, vx=0.0, vy=0.0, wz=0.0):
        t = Twist()
        t.linear.x, t.linear.y, t.angular.z = float(vx), float(vy), float(wz)
        self.pub_cmd.publish(t)

    def _publish_zero(self):
        for _ in range(max(1, self.zero_repeats)):
            self._publish_twist()

    def _set_status(self, state, **extra):
        self._status = {'state': state, **extra}
        if self._intent is not None:
            self._status.setdefault('action', self._intent.get('action'))
            self._status.setdefault('desc', describe_intent(self._intent, self.dance_titles))
        if self._intent_id is not None:
            self._status.setdefault('id', self._intent_id)
        self.pub_status.publish(String(data=json.dumps(self._status, ensure_ascii=False)))
        self._last_status_pub = self._now()

    # ------------------------------------------------------------------
    def _cancel(self, state, reason=''):
        was_active = self._plan is not None
        self._plan = None
        self._start = None
        self._publish_zero()
        if was_active or state == 'stopped':
            self._set_status(state, reason=reason)
        self._intent = None

    def _on_stop(self, _msg):
        self.get_logger().info('STOP')
        self._cancel('stopped', 'สั่งหยุด')

    def _on_intent(self, msg: String):
        try:
            raw = json.loads(msg.data)
        except json.JSONDecodeError:
            self.get_logger().error(f'intent ไม่ใช่ JSON: {msg.data!r}')
            return
        if not isinstance(raw, dict) or raw.get('action') in (None, 'unknown', 'chat', 'goto_object'):
            return
        if raw.get('action') == 'stop':
            self._on_stop(None)
            return
        if raw.get('action') in BEHAVIOR_ACTIONS:
            # เดินตาม/ตามหา -> behavior_node รับไป; executor เลิกคำสั่งเดิมของตัวเองเงียบๆ
            if self._plan is not None:
                self._plan = None
                self._intent = None
                self._publish_zero()
            return
        try:
            intent = validate_intent(raw, dance_names=set(self.dances))
            plan = build_plan(intent, self.limits, self.dances)
        except (IntentError, ValueError) as e:
            self.get_logger().error(f'intent ใช้ไม่ได้: {e}')
            self._plan = None
            self._intent = None
            self._publish_zero()
            self._set_status('error', reason=str(e))
            return

        if self._plan is not None:
            self.get_logger().info('คำสั่งใหม่ -> ยกเลิกคำสั่งเดิม')
        self._intent = intent
        self._intent_id = raw.get('id')
        self._plan = plan
        self._start = self._now()
        for n in plan.notes:
            self.get_logger().warn(n)
        self.get_logger().info(f'เริ่ม {intent} ({plan.duration:.2f} s)')
        self._set_status('running', progress=0.0, duration=round(plan.duration, 2),
                         notes=plan.notes)
        self._tick()

    def _tick(self):
        if self._plan is None:
            return
        elapsed = self._now() - self._start
        if elapsed < 0:  # sim time ย้อน (reset world)
            self._cancel('error', 'เวลาย้อนกลับ')
            return
        if elapsed > self.limits.max_action_time + 0.5:
            self._cancel('error', 'timeout')
            return
        tw = twist_at(self._plan, elapsed)
        if tw is None:
            self._plan = None
            self._publish_zero()
            self._set_status('done')
            self._intent = None
            return
        self._publish_twist(*tw)
        dur = self._plan.duration
        if self._now() - (self._last_status_pub or 0) > 0.25:
            self._set_status('running', progress=round(min(1.0, elapsed / dur), 3) if dur else 1.0,
                             duration=round(dur, 2), elapsed=round(elapsed, 2))

    def _heartbeat(self):
        if self._plan is None:
            self.pub_status.publish(String(data=json.dumps(
                {'state': 'idle', 'last': self._status.get('state')}, ensure_ascii=False)))

    def shutdown(self):
        was_active = self._plan is not None
        self._plan = None
        self._publish_zero()
        if self.pub_shutdown is not None and was_active:
            for _ in range(max(1, self.zero_repeats)):
                self.pub_shutdown.publish(Twist())


def main(args=None):
    # ปิด signal handler ของ rclpy: ถ้าให้ rclpy จัดการ Ctrl+C เอง context จะถูกปิดก่อน
    # ทำให้ส่ง zero twist ไม่ได้ และหุ่นจะค้างอยู่ที่ความเร็วล่าสุด
    rclpy.init(args=args, signal_handler_options=SignalHandlerOptions.NO)
    node = ExecutorNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        try:
            node.shutdown()          # ส่ง zero twist ขณะที่ context ยังใช้งานได้
        except Exception as e:  # noqa: BLE001
            print(f'executor_node: ส่ง zero twist ตอนปิดไม่สำเร็จ: {e}')
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
