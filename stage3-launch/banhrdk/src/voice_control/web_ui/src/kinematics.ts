// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// จลนศาสตร์หุ่นแมคคานัม (พิกัด ROS: +x หน้า, +y ซ้าย, +yaw ทวนเข็ม)

export interface Twist { vx: number; vy: number; wz: number }
export interface Pose2D { x: number; y: number; yaw: number }

export interface MecanumGeom {
  lx: number;      // ครึ่งระยะฐานล้อ (หน้า-หลัง) m
  ly: number;      // ครึ่งระยะล้อ (ซ้าย-ขวา) m
  r: number;       // รัศมีล้อ m
}

// ค่าจาก URDF ของ LUNA MECANUM: ล้ออยู่ที่ (±0.2, ±0.2), r = 0.05
export const LUNA_GEOM: MecanumGeom = { lx: 0.2, ly: 0.2, r: 0.05 };

export const WHEELS = ['front_left', 'front_right', 'rear_left', 'rear_right'] as const;
export type WheelName = typeof WHEELS[number];

/** inverse kinematics: ความเร็วตัวหุ่น -> ความเร็วเชิงมุมล้อ (rad/s, + = หมุนพาไปข้างหน้า) */
export function wheelSpeeds(t: Twist, g: MecanumGeom = LUNA_GEOM): Record<WheelName, number> {
  const k = g.lx + g.ly;
  return {
    front_left: (t.vx - t.vy - k * t.wz) / g.r,
    front_right: (t.vx + t.vy + k * t.wz) / g.r,
    rear_left: (t.vx + t.vy - k * t.wz) / g.r,
    rear_right: (t.vx - t.vy + k * t.wz) / g.r,
  };
}

/** forward kinematics: ความเร็วล้อ -> ความเร็วตัวหุ่น */
export function bodyTwist(w: Record<WheelName, number>, g: MecanumGeom = LUNA_GEOM): Twist {
  const k = g.lx + g.ly;
  return {
    vx: (g.r / 4) * (w.front_left + w.front_right + w.rear_left + w.rear_right),
    vy: (g.r / 4) * (-w.front_left + w.front_right + w.rear_left - w.rear_right),
    wz: (g.r / (4 * k)) * (-w.front_left + w.front_right - w.rear_left + w.rear_right),
  };
}

/** อินทิเกรตท่าทาง (twist อยู่ในเฟรมตัวหุ่น) */
export function integrate(p: Pose2D, t: Twist, dt: number): Pose2D {
  const yawMid = p.yaw + (t.wz * dt) / 2;
  const c = Math.cos(yawMid), s = Math.sin(yawMid);
  return {
    x: p.x + (t.vx * c - t.vy * s) * dt,
    y: p.y + (t.vx * s + t.vy * c) * dt,
    yaw: wrapAngle(p.yaw + t.wz * dt),
  };
}

export function wrapAngle(a: number): number {
  while (a > Math.PI) a -= 2 * Math.PI;
  while (a < -Math.PI) a += 2 * Math.PI;
  return a;
}

export function yawFromQuat(q: { x: number; y: number; z: number; w: number }): number {
  return Math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z));
}

/** จำลองหุ่นในเบราว์เซอร์ (โหมด preview / demo)
 *  อินทิเกรตตามเวลาที่คำสั่งมาถึงจริง (event-driven) ไม่ขึ้นกับ frame rate:
 *  ก่อนเปลี่ยนความเร็ว จะอินทิเกรตด้วยความเร็วเดิมจนถึงเวลาปัจจุบันก่อน */
export class MecanumSim {
  pose: Pose2D = { x: 0, y: 0, yaw: 0 };
  twist: Twist = { vx: 0, vy: 0, wz: 0 };
  wheelAngle: Record<WheelName, number> = { front_left: 0, front_right: 0, rear_left: 0, rear_right: 0 };
  private lastCmd = -Infinity;
  private lastT: number | null = null;

  constructor(private geom: MecanumGeom = LUNA_GEOM, private timeout = 0.6) {}

  command(t: Twist, now = performance.now() / 1000) {
    this.advance(now);
    this.twist = { ...t };
    this.lastCmd = now;
  }

  /** เรียกทุกเฟรม (dt ไม่ได้ใช้แล้ว เก็บไว้เพื่อความเข้ากันได้) */
  step(_dt?: number, now = performance.now() / 1000) { this.advance(now); }

  private advance(now: number) {
    if (this.lastT === null) { this.lastT = now; return; }
    // คำสั่งขาดหาย > timeout -> หยุดที่เวลา lastCmd + timeout (เหมือน twist_mux / base controller)
    const stopAt = this.lastCmd + this.timeout;
    if (this.lastT < stopAt && now > stopAt) {
      this.integrateTo(stopAt);
      this.twist = { vx: 0, vy: 0, wz: 0 };
    } else if (now > stopAt) {
      this.twist = { vx: 0, vy: 0, wz: 0 };
    }
    this.integrateTo(now);
  }

  private integrateTo(t: number) {
    const dt = t - (this.lastT ?? t);
    this.lastT = t;
    if (dt <= 0) return;
    const n = Math.max(1, Math.ceil(dt / 0.01));
    for (let i = 0; i < n; i++) this.pose = integrate(this.pose, this.twist, dt / n);
    const w = wheelSpeeds(this.twist, this.geom);
    for (const k of WHEELS) this.wheelAngle[k] += w[k] * dt;
  }

  reset() {
    this.pose = { x: 0, y: 0, yaw: 0 };
    this.twist = { vx: 0, vy: 0, wz: 0 };
  }
}
