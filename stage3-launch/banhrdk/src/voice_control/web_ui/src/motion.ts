// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// สำเนาแบบย่อของ motion_plan.py + dances.yaml สำหรับโหมด ?demo=1 (ไม่ต่อ ROS)
import type { Twist } from './kinematics';

export interface Intent {
  action: 'move' | 'strafe' | 'diagonal' | 'rotate' | 'dance' | 'stop' | 'follow' | 'find' | 'unknown' | 'chat';
  dir?: string; dist?: number; angle?: number; speed?: number; name?: string; target?: string;
  label?: string; source?: string; keywords?: string[]; text?: string;
}

export interface Segment extends Twist { t: number }

const LIN = 0.2, ANG = 0.6, MAX_LIN = 0.3, MAX_ANG = 1.0, MAX_T = 20;

const DIRS: Record<string, [number, number]> = {
  forward: [1, 0], backward: [-1, 0], left: [0, 1], right: [0, -1],
  forward_left: [1, 1], forward_right: [1, -1], backward_left: [-1, 1], backward_right: [-1, -1],
};

export const DANCES: Record<string, { repeat: number; steps: Array<Partial<Twist> & { t: number }> }> = {
  dance: { repeat: 2, steps: [
    { vy: 0.2, t: 0.6 }, { vy: -0.2, t: 0.6 }, { wz: 1.0, t: 0.8 }, { wz: -1.0, t: 0.8 },
    { vx: 0.15, t: 0.5 }, { vx: -0.15, t: 0.5 }] },
  shake: { repeat: 4, steps: [{ wz: 0.9, t: 0.35 }, { wz: -0.9, t: 0.35 }] },
  square: { repeat: 1, steps: [
    { vx: 0.2, t: 2 }, { vy: 0.2, t: 2 }, { vx: -0.2, t: 2 }, { vy: -0.2, t: 2 }] },
  circle: { repeat: 1, steps: [{ vx: 0.15, wz: 0.6, t: 10.5 }] },
  side_step: { repeat: 3, steps: [{ vy: 0.2, t: 0.5 }, { vy: -0.2, t: 0.5 }] },
};

export function buildPlan(it: Intent): Segment[] {
  const segs: Segment[] = [];
  if (it.action === 'move' || it.action === 'strafe' || it.action === 'diagonal') {
    const sp = Math.min(it.speed ?? LIN, MAX_LIN);
    const [ux, uy] = DIRS[it.dir ?? 'forward'];
    const n = Math.hypot(ux, uy);
    segs.push({ vx: (ux / n) * sp, vy: (uy / n) * sp, wz: 0, t: Math.min(it.dist ?? 0.5, 3) / sp });
  } else if (it.action === 'rotate') {
    const w = Math.min(it.speed ?? ANG, MAX_ANG);
    const sign = it.dir === 'right' ? -1 : 1;
    segs.push({ vx: 0, vy: 0, wz: sign * w, t: (Math.min(it.angle ?? 90, 720) * Math.PI) / 180 / w });
  } else if (it.action === 'dance') {
    const d = DANCES[it.name ?? 'dance'] ?? DANCES.dance;
    for (let i = 0; i < d.repeat; i++) {
      for (const s of d.steps) segs.push({ vx: s.vx ?? 0, vy: s.vy ?? 0, wz: s.wz ?? 0, t: s.t });
    }
  }
  // timeout รวม
  let total = 0;
  const out: Segment[] = [];
  for (const s of segs) {
    if (total + s.t > MAX_T) { if (MAX_T - total > 1e-3) out.push({ ...s, t: MAX_T - total }); break; }
    out.push(s); total += s.t;
  }
  return out;
}

export function twistAt(plan: Segment[], elapsed: number): Twist | null {
  let t0 = 0;
  for (const s of plan) {
    if (elapsed < t0 + s.t) return { vx: s.vx, vy: s.vy, wz: s.wz };
    t0 += s.t;
  }
  return null;
}

export const planDuration = (plan: Segment[]) => plan.reduce((a, s) => a + s.t, 0);
