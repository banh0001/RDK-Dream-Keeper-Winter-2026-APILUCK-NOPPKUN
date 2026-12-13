// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// เชื่อม ROS ผ่าน rosbridge (wss://<host>/rosbridge -> web_server proxy -> ws://127.0.0.1:9090)
import ROSLIB from 'roslib';
import { yawFromQuat, type Pose2D, type Twist, type WheelName } from './kinematics';
import type { Scan } from './lidar';

export type RobotMode = 'connecting' | 'preview' | 'sim' | 'real' | 'demo' | 'offline';

export interface RosEvents {
  onMode(mode: RobotMode): void;
  onOdom(pose: Pose2D, twist: Twist): void;
  onJointStates(angles: Partial<Record<WheelName, number>>): void;
  onCmdVoice(t: Twist): void;
  onRobotDescription(xml: string, from: string): void;
  onScan(scan: Scan): void;
  onTfStatic(tf: StaticTf): void;
  /** เชื่อม rosbridge ได้ (ทุกครั้งที่ต่อใหม่) — ให้ส่วนอื่น (แผนที่/นำทาง) subscribe ต่อ */
  onConnected?(ros: ROSLIB.Ros): void;
}

/** child_frame -> { parent, translation, rotation } จาก /tf_static */
export type StaticTf = Map<string, { parent: string; t: [number, number, number]; q: [number, number, number, number] }>;

const WHEEL_JOINTS: Record<string, WheelName> = {};
for (const n of ['front_left', 'front_right', 'rear_left', 'rear_right'] as WheelName[]) {
  WHEEL_JOINTS[`${n}_wheel_joint`] = n;
}

export class RosLink {
  private ros: ROSLIB.Ros | null = null;
  private lastOdom = 0;
  private lastClock = 0;
  private mode: RobotMode = 'connecting';
  private retry = 1000;
  private watchdog: number | undefined;

  private staticTf: StaticTf = new Map();

  constructor(private ev: RosEvents, private odomTopic = '/odom', private scanTopic = '/scan') {}

  connect() {
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const ros = new ROSLIB.Ros({ url: `${proto}//${location.host}/rosbridge` });
    this.ros = ros;
    ros.on('connection', () => {
      this.retry = 1000;
      this.subscribe(ros);
      this.ev.onConnected?.(ros);
      this.setMode('preview');
      window.clearInterval(this.watchdog);
      this.watchdog = window.setInterval(() => this.updateMode(), 500);
    });
    const lost = () => {
      if (this.ros !== ros) return;
      this.ros = null;
      window.clearInterval(this.watchdog);
      this.setMode('offline');
      window.setTimeout(() => this.connect(), this.retry);
      this.retry = Math.min(this.retry * 2, 10000);
    };
    ros.on('close', lost);
    ros.on('error', lost);
  }

  private subscribe(ros: ROSLIB.Ros) {
    // robot_description: 1) parameter ของ robot_state_publisher ผ่าน rosapi  2) topic (transient_local)
    const t0 = performance.now();
    console.log('[URDF] ขอ parameter /robot_state_publisher:robot_description ผ่าน rosapi');
    new ROSLIB.Param({ ros, name: '/robot_state_publisher:robot_description' }).get(
      (v) => {
        if (typeof v === 'string' && v.length > 0) {
          console.log(`[URDF] ได้จาก rosapi param (${Math.round(performance.now() - t0)} ms)`);
          this.ev.onRobotDescription(v, 'rosapi param');
        } else console.warn('[URDF] rosapi param ว่าง', v);
      },
      (err) => console.warn('[URDF] rosapi param ไม่ได้:', err),
    );
    new ROSLIB.Topic<{ data: string }>({ ros, name: '/robot_description', messageType: 'std_msgs/msg/String' })
      .subscribe((m) => {
        if (!m.data) return;
        console.log(`[URDF] ได้จาก topic /robot_description (${Math.round(performance.now() - t0)} ms)`);
        this.ev.onRobotDescription(m.data, 'topic /robot_description');
      });

    new ROSLIB.Topic<any>({ ros, name: this.odomTopic, messageType: 'nav_msgs/msg/Odometry', throttle_rate: 33 })
      .subscribe((m) => {
        this.lastOdom = performance.now();
        const p = m.pose.pose;
        const tw = m.twist.twist;
        this.ev.onOdom(
          { x: p.position.x, y: p.position.y, yaw: yawFromQuat(p.orientation) },
          { vx: tw.linear.x, vy: tw.linear.y, wz: tw.angular.z },
        );
      });

    new ROSLIB.Topic<any>({ ros, name: '/joint_states', messageType: 'sensor_msgs/msg/JointState', throttle_rate: 33 })
      .subscribe((m) => {
        const out: Partial<Record<WheelName, number>> = {};
        (m.name as string[]).forEach((n, i) => {
          const key = WHEEL_JOINTS[n];
          if (key && m.position?.[i] !== undefined) out[key] = m.position[i];
        });
        if (Object.keys(out).length) this.ev.onJointStates(out);
      });

    // preview: /cmd_vel_voice (มี twist_mux) หรือ /cmd_vel (use_twist_mux:=false หรือ teleop)
    for (const name of ['/cmd_vel_voice', '/cmd_vel']) {
      new ROSLIB.Topic<any>({ ros, name, messageType: 'geometry_msgs/msg/Twist' })
        .subscribe((m) => this.ev.onCmdVoice({ vx: m.linear.x, vy: m.linear.y, wz: m.angular.z }));
    }

    // ไลดาร์ (ไม่เอา intensities ไม่ได้ จึงจำกัดความถี่ไว้ ~10 Hz)
    new ROSLIB.Topic<Scan>({ ros, name: this.scanTopic, messageType: 'sensor_msgs/msg/LaserScan', throttle_rate: 100, queue_length: 1 })
      .subscribe((m) => this.ev.onScan(m));

    // transform คงที่ (เช่น base_link -> laser) ใช้หาตำแหน่งไลดาร์เมื่อ URDF ไม่มี link นั้น
    new ROSLIB.Topic<any>({ ros, name: '/tf_static', messageType: 'tf2_msgs/msg/TFMessage' })
      .subscribe((m) => {
        for (const tr of m.transforms ?? []) {
          const t = tr.transform.translation, q = tr.transform.rotation;
          this.staticTf.set(tr.child_frame_id.replace(/^\//, ''), {
            parent: tr.header.frame_id.replace(/^\//, ''), t: [t.x, t.y, t.z], q: [q.x, q.y, q.z, q.w],
          });
        }
        this.ev.onTfStatic(this.staticTf);
      });

    // มี /clock = Gazebo (sim)
    new ROSLIB.Topic<any>({ ros, name: '/clock', messageType: 'rosgraph_msgs/msg/Clock', throttle_rate: 1000 })
      .subscribe(() => { this.lastClock = performance.now(); });
  }

  private updateMode() {
    const now = performance.now();
    if (now - this.lastOdom < 1500) this.setMode(now - this.lastClock < 3000 ? 'sim' : 'real');
    else this.setMode('preview');
  }

  private setMode(m: RobotMode) {
    if (m !== this.mode) { this.mode = m; this.ev.onMode(m); }
  }

  get current() { return this.mode; }
}
