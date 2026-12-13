// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// แผนที่ + เดินอัตโนมัติ: คุยกับ nav_node ผ่าน rosbridge
//   /nav/cmd (String JSON) -> nav_node     /nav/state (String JSON, latched) <- nav_node
//   /nav/odom_in_map = transform map->odom  /map, /plan, /global_costmap/costmap ไว้วาด
import ROSLIB from 'roslib';
import { yawFromQuat, type Pose2D } from './kinematics';

export type NavMode = 'idle' | 'mapping' | 'navigation';
export type StackState = 'off' | 'starting' | 'ready' | 'stopping' | 'error' | 'external';
export interface Waypoint { x: number; y: number; yaw: number }

export interface NavState {
  mode: NavMode;
  stack: StackState;
  stack_note: string;
  busy: string;
  map: string;
  maps: string[];
  waypoints: Record<string, Waypoint>;
  goal: (Waypoint & { name: string }) | null;
  goal_state: string;
  feedback: { dist?: number; eta?: number; recoveries?: number; time?: number };
  robot: [number, number, number] | null;
  message: string;
}

export interface SeenObject { id: number; cls: string; th: string; x: number; y: number; hits: number; last: number }
export interface ObjectsState { enabled: boolean; active: boolean; map: string | null; objects: SeenObject[] }

export interface Grid {
  width: number; height: number; resolution: number;
  origin: Pose2D;
  data: ArrayLike<number>;
  stamp: number;
}

export interface NavEvents {
  onState(s: NavState): void;
  onMap(g: Grid | null): void;
  onCostmap(g: Grid | null): void;
  onPlan(pts: Array<[number, number]>): void;
  onOdomInMap(p: Pose2D): void;
  onObjects(s: ObjectsState): void;
}

function toGrid(m: any): Grid | null {
  const i = m?.info;
  if (!i || !i.width || !i.height || !m.data) return null;
  const o = i.origin;
  return {
    width: i.width, height: i.height, resolution: i.resolution,
    origin: { x: o.position.x, y: o.position.y, yaw: yawFromQuat(o.orientation) },
    data: m.data, stamp: performance.now(),
  };
}

export class NavLink {
  private ros: ROSLIB.Ros | null = null;
  private cmd: ROSLIB.Topic<{ data: string }> | null = null;
  private objCmd: ROSLIB.Topic<{ data: string }> | null = null;
  private mapTopic: ROSLIB.Topic | null = null;
  private costTopic: ROSLIB.Topic | null = null;
  private planTopic: ROSLIB.Topic | null = null;
  private wantCost = false;
  private wantPlan = true;
  private lastMap = 0;
  private lastStack = '';
  private lastMode = '';
  private retryTimer: number | undefined;
  state: NavState | null = null;

  constructor(private ev: NavEvents) {}

  attach(ros: ROSLIB.Ros) {
    this.ros = ros;
    this.state = null;
    this.cmd = new ROSLIB.Topic<{ data: string }>({ ros, name: '/nav/cmd', messageType: 'std_msgs/msg/String' });
    this.cmd.advertise();
    new ROSLIB.Topic<{ data: string }>({ ros, name: '/nav/state', messageType: 'std_msgs/msg/String' })
      .subscribe((m) => {
        try { this.onState(JSON.parse(m.data) as NavState); } catch (e) { console.warn('[NAV] state', e); }
      });
    new ROSLIB.Topic<any>({ ros, name: '/nav/odom_in_map', messageType: 'geometry_msgs/msg/PoseStamped', throttle_rate: 50 })
      .subscribe((m) => {
        const p = m.pose;
        this.ev.onOdomInMap({ x: p.position.x, y: p.position.y, yaw: yawFromQuat(p.orientation) });
      });
    this.objCmd = new ROSLIB.Topic<{ data: string }>({ ros, name: '/objects/cmd', messageType: 'std_msgs/msg/String' });
    this.objCmd.advertise();
    new ROSLIB.Topic<{ data: string }>({ ros, name: '/objects/state', messageType: 'std_msgs/msg/String' })
      .subscribe((m) => {
        try { this.ev.onObjects(JSON.parse(m.data) as ObjectsState); } catch (e) { console.warn('[NAV] objects', e); }
      });
    this.subscribeMap();
    this.setPlan(this.wantPlan);
    this.setCostmap(this.wantCost);
    // ขอสถานะทันที (เผื่อ latched ไม่มาเพราะ rosbridge subscribe ก่อน nav_node advertise)
    window.setTimeout(() => this.send({ op: 'refresh' }), 400);
  }

  get connected() { return !!this.ros?.isConnected; }

  send(cmd: Record<string, unknown>): boolean {
    if (!this.cmd || !this.connected) return false;
    this.cmd.publish({ data: JSON.stringify(cmd) });
    return true;
  }

  sendObjects(cmd: Record<string, unknown>): boolean {
    if (!this.objCmd || !this.connected) return false;
    this.objCmd.publish({ data: JSON.stringify(cmd) });
    return true;
  }

  /** subscribe /map ใหม่: rosbridge เลือก QoS transient_local ตอน subscribe เฉพาะเมื่อมี publisher อยู่แล้ว
   *  (map_server ส่งแผนที่ครั้งเดียว) จึงต้อง subscribe ใหม่ทุกครั้งที่ stack เปลี่ยน */
  private subscribeMap() {
    if (!this.ros) return;
    this.mapTopic?.unsubscribe();
    this.mapTopic = new ROSLIB.Topic<any>({
      ros: this.ros, name: '/map', messageType: 'nav_msgs/msg/OccupancyGrid',
      throttle_rate: 1000, queue_length: 1, compression: 'cbor',
    });
    this.mapTopic.subscribe((m) => {
      const g = toGrid(m);
      if (g) { this.lastMap = performance.now(); this.ev.onMap(g); }
    });
  }

  setCostmap(on: boolean) {
    this.wantCost = on;
    this.costTopic?.unsubscribe();
    this.costTopic = null;
    if (!on) { this.ev.onCostmap(null); return; }
    if (!this.ros) return;
    this.costTopic = new ROSLIB.Topic<any>({
      ros: this.ros, name: '/global_costmap/costmap', messageType: 'nav_msgs/msg/OccupancyGrid',
      throttle_rate: 1000, queue_length: 1, compression: 'cbor',
    });
    this.costTopic.subscribe((m) => this.ev.onCostmap(toGrid(m)));
  }

  setPlan(on: boolean) {
    this.wantPlan = on;
    this.planTopic?.unsubscribe();
    this.planTopic = null;
    if (!on) { this.ev.onPlan([]); return; }
    if (!this.ros) return;
    this.planTopic = new ROSLIB.Topic<any>({
      ros: this.ros, name: '/plan', messageType: 'nav_msgs/msg/Path', throttle_rate: 300, queue_length: 1,
    });
    this.planTopic.subscribe((m) => {
      const poses = (m.poses ?? []) as Array<{ pose: { position: { x: number; y: number } } }>;
      // บางลง: เหลือไม่เกิน ~400 จุด
      const step = Math.max(1, Math.ceil(poses.length / 400));
      const pts: Array<[number, number]> = [];
      for (let i = 0; i < poses.length; i += step) pts.push([poses[i].pose.position.x, poses[i].pose.position.y]);
      if (poses.length) { const l = poses[poses.length - 1].pose.position; pts.push([l.x, l.y]); }
      this.ev.onPlan(pts);
    });
  }

  private onState(s: NavState) {
    const active = s.stack === 'ready' || s.stack === 'starting' || s.stack === 'external';
    if (s.stack !== this.lastStack || s.mode !== this.lastMode) {
      if (!active) { this.ev.onMap(null); this.ev.onPlan([]); }
      else this.scheduleMapRetry();
      this.lastStack = s.stack; this.lastMode = s.mode;
    }
    if (!s.goal) this.ev.onPlan([]);
    this.state = s;
    this.ev.onState(s);
  }

  /** subscribe /map ซ้ำจนกว่าจะได้แผนที่ (map_server/slam อาจขึ้นช้ากว่า nav_node) */
  private scheduleMapRetry() {
    window.clearTimeout(this.retryTimer);
    const since = performance.now();
    const tick = (delay: number) => {
      this.retryTimer = window.setTimeout(() => {
        const s = this.state;
        if (!s || !(s.stack === 'ready' || s.stack === 'starting' || s.stack === 'external')) return;
        if (this.lastMap > since) return;
        this.subscribeMap();
        tick(Math.min(delay * 1.6, 8000));
      }, delay);
    };
    tick(1500);
  }
}

/** pose บน map = (map->odom) ∘ (pose บน odom) */
export function compose(a: Pose2D, b: Pose2D): Pose2D {
  const c = Math.cos(a.yaw), s = Math.sin(a.yaw);
  return { x: a.x + c * b.x - s * b.y, y: a.y + s * b.x + c * b.y, yaw: a.yaw + b.yaw };
}
