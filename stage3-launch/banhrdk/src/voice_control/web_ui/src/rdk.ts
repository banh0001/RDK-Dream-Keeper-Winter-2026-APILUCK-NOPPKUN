// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// แท็บ "RDK X5": สถานะการประมวลผลบนบอร์ดแบบเรียลไทม์ จาก /rdk/status (rdk_monitor.py บนบอร์ด, 1 Hz)
const $ = (id: string) => document.getElementById(id)!;

export interface RdkStatus {
  host: string; stamp: number; uptime: number;
  cpu: { total: number | null; cores: number[]; load: number[] };
  mem: { used_mb: number; total_mb: number; pct: number | null };
  temp: Record<string, number>;
  bpu: { load: number | null; mhz: number | null }[];
  yolo: { fps: number; ms: number | null; state: string | null; model: string | null; objects: [string, number, (number | null)?, (string | null)?][]; n: number };
  topics: Record<string, number>;
}

/** ความถี่ที่ควรได้ของแต่ละ topic (ต่ำกว่า min = เตือน) */
const TOPICS: { topic: string; label: string; min: number }[] = [
  { topic: '/scan', label: 'LiDAR /scan', min: 5 },
  { topic: '/odom/unfiltered', label: 'ล้อ (ESP32)', min: 10 },
  { topic: '/imu/data', label: 'IMU', min: 10 },
  { topic: '/odom', label: 'EKF /odom', min: 10 },
];

const HISTORY = 60;   // วินาที

class Spark {
  private data: number[] = [];
  private ctx: CanvasRenderingContext2D;
  constructor(private canvas: HTMLCanvasElement, private max: number, private color: string) {
    this.ctx = canvas.getContext('2d')!;
  }
  push(v: number | null) {
    this.data.push(v ?? 0);
    if (this.data.length > HISTORY) this.data.shift();
    this.draw();
  }
  private draw() {
    const c = this.canvas, dpr = window.devicePixelRatio || 1;
    const w = c.clientWidth, h = c.clientHeight;
    if (!w || !h) return;   // แท็บซ่อนอยู่
    if (c.width !== Math.round(w * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
    const g = this.ctx;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    if (this.data.length < 2) return;
    const max = Math.max(this.max, ...this.data);
    const step = w / (HISTORY - 1), x0 = w - (this.data.length - 1) * step;
    const y = (v: number) => h - 2 - (v / max) * (h - 4);
    g.beginPath();
    this.data.forEach((v, i) => (i ? g.lineTo(x0 + i * step, y(v)) : g.moveTo(x0, y(v))));
    g.strokeStyle = this.color; g.lineWidth = 1.6; g.stroke();
    g.lineTo(w, h); g.lineTo(x0, h); g.closePath();
    g.fillStyle = this.color + '22'; g.fill();
  }
  redraw() { this.draw(); }
}

const fmtUptime = (s: number) => {
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  return h ? `${h} ชม. ${m} นาที` : `${m} นาที`;
};
const level = (v: number | null | undefined, warn: number, bad: number) =>
  v == null ? '' : v >= bad ? 'bad' : v >= warn ? 'warn' : 'ok';

export class RdkCard {
  private last = 0;
  private sparks: Record<string, Spark>;
  private chip = $('rdk-chip');
  private dot = $('rdk-dot');
  /** ตั้งจาก main.ts: กดชิปแล้วเปิดแท็บนี้ */
  onOpen: () => void = () => undefined;

  constructor() {
    const css = getComputedStyle(document.documentElement);
    const teal = css.getPropertyValue('--teal').trim() || '#2ee6c8';
    this.sparks = {
      cpu: new Spark($('rdk-cpu-spark') as HTMLCanvasElement, 100, teal),
      bpu: new Spark($('rdk-bpu-spark') as HTMLCanvasElement, 100, '#b28cff'),
      fps: new Spark($('rdk-fps-spark') as HTMLCanvasElement, 15, '#ffc45c'),
      temp: new Spark($('rdk-temp-spark') as HTMLCanvasElement, 80, '#ff8a3d'),
    };
    $('rdk-topics').innerHTML = TOPICS.map((t) =>
      `<li data-topic="${t.topic}"><span>${t.label}</span><b>—</b></li>`).join('');
    this.chip.addEventListener('click', () => this.onOpen());
    window.setInterval(() => this.checkStale(), 1000);
    this.checkStale();
  }

  /** เรียกเมื่อเปิดแท็บ (canvas เพิ่งมีขนาด) */
  redraw() { Object.values(this.sparks).forEach((s) => s.redraw()); }

  update(d: RdkStatus) {
    this.last = performance.now();
    $('tab-rdk').classList.remove('stale');
    const cpu = d.cpu?.total ?? null;
    const bpu = d.bpu?.[0]?.load ?? null;
    const tcpu = d.temp?.cpu ?? Math.max(...Object.values(d.temp ?? {}), 0);
    const y = d.yolo ?? ({} as RdkStatus['yolo']);

    this.stat('cpu', cpu == null ? '—' : `${cpu.toFixed(0)}%`, level(cpu, 70, 90));
    this.stat('bpu', bpu == null ? '—' : `${bpu}%`, level(bpu, 85, 98),
      d.bpu?.[0]?.mhz ? `${d.bpu[0].mhz} MHz` : '');
    this.stat('fps', y.fps ? `${y.fps.toFixed(1)}` : '0', y.state === 'off' ? '' : y.fps < 5 ? 'warn' : 'ok',
      y.ms != null ? `${y.ms.toFixed(0)} ms/เฟรม` : y.state === 'off' ? 'YOLO ไม่ได้เปิด' : y.state ?? '');
    this.stat('temp', tcpu ? `${tcpu.toFixed(0)}°C` : '—', level(tcpu, 70, 85),
      d.temp?.ddr != null ? `DDR ${d.temp.ddr.toFixed(0)}°C` : '');
    this.sparks.cpu.push(cpu); this.sparks.bpu.push(bpu); this.sparks.fps.push(y.fps ?? 0); this.sparks.temp.push(tcpu);

    $('rdk-cores').innerHTML = (d.cpu?.cores ?? []).map((v, i) =>
      `<div class="core ${level(v, 70, 90)}" title="คอร์ ${i}: ${v}%"><i style="height:${Math.min(100, v)}%"></i><span>${i}</span></div>`).join('');
    const m = d.mem;
    if (m) {
      $('rdk-mem-bar').style.width = `${m.pct ?? 0}%`;
      $('rdk-mem').textContent = `${(m.used_mb / 1024).toFixed(1)} / ${(m.total_mb / 1024).toFixed(1)} GB`;
    }
    $('rdk-load').textContent = d.cpu?.load?.map((v) => v.toFixed(2)).join(' · ') ?? '—';

    const objs = y.objects ?? [];
    $('rdk-objs').innerHTML = objs.length
      ? objs.map(([name, n, dist, src]) => `<span class="tag">${esc(name)}${n > 1 ? ` ×${n}` : ''}` +
        `${dist != null ? ` · ${src === 'lidar' ? dist.toFixed(2) : '≈' + dist.toFixed(1)} ม.` : ''}</span>`).join('')
      : `<span class="muted">${y.state === 'off' ? 'YOLO ไม่ได้เปิด' : 'ไม่เห็นวัตถุ'}</span>`;
    $('rdk-model').textContent = y.model ? y.model.replace(/\.bin$/, '') : '';

    for (const t of TOPICS) {
      const li = document.querySelector<HTMLLIElement>(`#rdk-topics li[data-topic="${t.topic}"]`)!;
      const hz = d.topics?.[t.topic] ?? 0;
      li.className = hz <= 0 ? 'bad' : hz < t.min ? 'warn' : 'ok';
      li.querySelector('b')!.textContent = hz > 0 ? `${hz.toFixed(1)} Hz` : 'ไม่มีข้อมูล';
    }
    $('rdk-host').textContent = `${d.host} · เปิดมา ${fmtUptime(d.uptime)}`;

    const warn = [cpu != null && cpu >= 90, tcpu >= 85, TOPICS.some((t) => (d.topics?.[t.topic] ?? 0) <= 0)].some(Boolean);
    this.chip.className = `chip chip-btn ${warn ? 'warn' : 'ok'}`;
    this.chip.textContent = `RDK: ${cpu != null ? cpu.toFixed(0) : '—'}% · ${tcpu ? tcpu.toFixed(0) + '°C' : '—'}` +
      (y.fps ? ` · YOLO ${y.fps.toFixed(1)} fps` : '');
    this.dot.className = `tab-dot ${warn ? 'busy' : 'ready'}`;
  }

  private stat(key: string, value: string, cls: string, sub = '') {
    const el = $(`rdk-${key}`);
    el.textContent = value;
    el.className = `v ${cls}`;
    const s = document.getElementById(`rdk-${key}-sub`);
    if (s) s.textContent = sub;
  }

  private checkStale() {
    if (this.last && performance.now() - this.last < 3500) return;
    $('tab-rdk').classList.add('stale');
    $('rdk-host').textContent = 'ไม่ได้รับ /rdk/status — บอร์ดรัน run_robot.sh อยู่ไหม / ROS_DOMAIN_ID ตรงกันไหม';
    this.chip.className = 'chip chip-btn bad';
    this.chip.textContent = 'RDK: ไม่มีข้อมูล';
    this.dot.className = this.last ? 'tab-dot bad' : 'tab-dot';
  }
}

function esc(s: string) {
  return s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]!));
}
