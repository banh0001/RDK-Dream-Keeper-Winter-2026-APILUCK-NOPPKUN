// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// ?demo=1 : เล่นลำดับคำสั่งจำลอง (ไม่ต้องต่อ ROS/เสียง) — หุ่น 3D ขยับตามแผนเดียวกับ executor
import { buildPlan, planDuration, twistAt, type Intent, type Segment } from './motion';
import type { Twist } from './kinematics';

export interface DemoStep {
  heard: string;
  keywords: string[];
  intent: Intent;
  reply: string;
}

export const DEMO_SCRIPT: DemoStep[] = [
  { heard: 'เดินหน้าหนึ่งเมตร', keywords: ['เดินหน้าหนึ่งเมตร'],
    intent: { action: 'move', dir: 'forward', dist: 1, label: 'เดินหน้า 1 ม.', source: 'keyword' }, reply: 'เดินหน้า 1 เมตรครับ' },
  { heard: 'สไลด์ซ้ายห้าสิบเซน', keywords: ['สไลด์ซ้ายห้าสิบเซน'],
    intent: { action: 'strafe', dir: 'left', dist: 0.5, label: 'สไลด์ซ้าย 0.5 ม.', source: 'keyword' }, reply: 'สไลด์ซ้าย 0.5 เมตรครับ' },
  { heard: 'หมุนขวาเก้าสิบองศา', keywords: ['หมุนขวาเก้าสิบองศา'],
    intent: { action: 'rotate', dir: 'right', angle: 90, label: 'หมุนขวา 90°', source: 'keyword' }, reply: 'หมุนขวา 90 องศาครับ' },
  { heard: 'วิ่งเฉียงหน้าขวาหน่อย', keywords: ['เฉียงหน้าขวา'],
    intent: { action: 'diagonal', dir: 'forward_right', dist: 0.5, label: 'เฉียงหน้าขวา 0.5 ม.', source: 'keyword' }, reply: 'วิ่งเฉียงหน้าขวา 0.5 เมตรครับ' },
  { heard: 'โชว์อะไรสนุกๆ หน่อย', keywords: [],
    intent: { action: 'dance', name: 'dance', label: 'เต้น · เต้นรำ', source: 'llm' }, reply: 'ได้เลย เต้นท่าเต้นรำครับ' },
  { heard: 'ส่ายไปมา', keywords: ['ส่าย'],
    intent: { action: 'dance', name: 'shake', label: 'เต้น · ส่าย', source: 'keyword' }, reply: 'ได้เลย เต้นท่าส่ายครับ' },
  { heard: 'ถอยหลังครึ่งเมตร', keywords: ['ถอยหลังครึ่งเมตร'],
    intent: { action: 'move', dir: 'backward', dist: 0.5, label: 'ถอยหลัง 0.5 ม.', source: 'keyword' }, reply: 'ถอยหลัง 0.5 เมตรครับ' },
];

export interface DemoHooks {
  phase(p: 'listen' | 'asr' | 'think' | 'reply' | 'move' | 'done', step: DemoStep): void;
  progress(p: number): void;
  drive(t: Twist): void;
}

/** ตัวรัน plan ในเบราว์เซอร์ (ใช้ทั้งใน demo และปุ่มลัดตอน demo) */
export class LocalExecutor {
  private plan: Segment[] = [];
  private start = 0;
  private resolve: (() => void) | null = null;
  constructor(private hooks: Pick<DemoHooks, 'progress' | 'drive'>) {}

  run(it: Intent): Promise<void> {
    this.cancel();
    if (it.action === 'stop' || it.action === 'unknown') { this.hooks.drive({ vx: 0, vy: 0, wz: 0 }); return Promise.resolve(); }
    this.plan = buildPlan(it);
    this.start = performance.now() / 1000;
    return new Promise((res) => { this.resolve = res; });
  }

  cancel() {
    this.plan = [];
    this.hooks.drive({ vx: 0, vy: 0, wz: 0 });
    const r = this.resolve; this.resolve = null; r?.();
  }

  get running() { return this.plan.length > 0; }

  tick() {
    if (!this.plan.length) return;
    const el = performance.now() / 1000 - this.start;
    const tw = twistAt(this.plan, el);
    if (!tw) { this.hooks.progress(1); this.cancel(); return; }
    this.hooks.drive(tw);
    this.hooks.progress(el / planDuration(this.plan));
  }
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export async function runDemo(hooks: DemoHooks, exec: LocalExecutor, isAlive: () => boolean) {
  while (isAlive()) {
    for (const step of DEMO_SCRIPT) {
      if (!isAlive()) return;
      hooks.phase('listen', step); await sleep(1300);
      hooks.phase('asr', step); await sleep(450);
      hooks.phase('think', step); await sleep(step.intent.source === 'llm' ? 1600 : 350);
      hooks.phase('reply', step);
      hooks.phase('move', step);
      await exec.run(step.intent);
      hooks.phase('done', step);
      await sleep(900);
    }
  }
}
