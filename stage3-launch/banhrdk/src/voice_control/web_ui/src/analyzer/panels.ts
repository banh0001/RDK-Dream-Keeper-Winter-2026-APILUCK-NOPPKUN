// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// แผงแสดงผลของ Data Analyzer: plot / xy / scan / image / map / msg / log / stats
import uPlot from 'uplot';
import {
  PALETTE, esc, fmtTime, kindOfType, sigKey,
  type DataSource, type EventItem, type MapData, type ScanData, type Signal, type TopicKind,
} from './types';

export type PanelType = 'plot' | 'xy' | 'scan' | 'image' | 'map' | 'msg' | 'log' | 'stats';

export const PANEL_TITLE: Record<PanelType, string> = {
  plot: '📈 กราฟตามเวลา', xy: '〰 กราฟ XY / เส้นทาง', scan: '📡 ไลดาร์', image: '📷 ภาพ',
  map: '🗺 แผนที่', msg: '🧾 ข้อความดิบ', log: '💬 Log / เหตุการณ์', stats: '📊 สถิติ',
};

export interface PanelConfig {
  type: PanelType;
  signals?: Signal[];            // plot
  topic?: string;                // scan/image/map/msg/xy
  x?: string; y?: string; yaw?: string;   // xy
  pose?: string; plan?: string;  // map overlay
  topics?: string[];             // log
  title?: string;
}

/** สิ่งที่แผงต้องรู้จากแอป */
export interface Ctx {
  src(): DataSource;
  time(): number;
  seek(t: number): void;
  view(): [number, number] | null;            // ช่วงที่ซูม (null = ทั้งหมด)
  setView(v: [number, number] | null): void;
  selection(): [number, number] | null;
  live(): boolean;
  plotSignals(): Signal[];                    // สัญญาณจากกราฟทุกแผง (ให้แผงสถิติ)
  colorOf(s: Signal): string;
  activate(p: Panel): void;
  changed(): void;                             // config เปลี่ยน -> บันทึก layout
  remove(p: Panel): void;
  toast(msg: string, bad?: boolean): void;
  exportPanelData(p: Panel): void;
}

const css = (n: string, fb: string) => getComputedStyle(document.documentElement).getPropertyValue(n).trim() || fb;

export abstract class Panel {
  readonly el: HTMLElement;
  protected body: HTMLElement;
  protected head: HTMLElement;
  protected tools: HTMLElement;
  private lastT = -1;

  constructor(readonly ctx: Ctx, public cfg: PanelConfig) {
    this.el = document.createElement('section');
    this.el.className = `apanel p-${cfg.type}`;
    this.el.innerHTML = `<header class="ap-head"><b class="ap-title"></b><div class="ap-tools"></div>
      <button class="ap-btn" data-a="png" title="บันทึกรูป PNG">🖼</button>
      <button class="ap-btn" data-a="max" title="ขยายเต็มจอ">⤢</button>
      <button class="ap-btn" data-a="close" title="ปิดแผงนี้">✕</button></header><div class="ap-body"></div>`;
    this.head = this.el.querySelector('.ap-head')!;
    this.tools = this.el.querySelector('.ap-tools')!;
    this.body = this.el.querySelector('.ap-body')!;
    this.el.querySelector<HTMLElement>('.ap-title')!.textContent = cfg.title ?? PANEL_TITLE[cfg.type];
    this.el.addEventListener('pointerdown', () => ctx.activate(this), true);
    this.head.addEventListener('click', (e) => {
      const a = (e.target as HTMLElement).closest<HTMLElement>('[data-a]')?.dataset.a;
      if (a === 'close') ctx.remove(this);
      if (a === 'max') { this.el.classList.toggle('maxed'); window.setTimeout(() => this.resize(), 30); }
      if (a === 'png') void this.exportPng(false);
    });
  }

  /** topic ที่แผงต้องใช้ (โหมดเรียลไทม์จะ subscribe ให้) */
  abstract topics(): string[];
  /** โหลดข้อมูลใหม่ทั้งหมด (เปลี่ยนแหล่งข้อมูล/ตั้งค่า/ช่วงซูม) */
  abstract reload(): Promise<void> | void;
  /** เวลาเปลี่ยน (เล่น/เลื่อน) — ทำงานเบาๆ */
  tick(t: number) {
    if (Math.abs(t - this.lastT) < 1e-4) return;
    this.lastT = t;
    this.onTime(t);
  }
  protected onTime(_t: number) { /* ใช้ใน subclass */ }
  resize() { /* ใช้ใน subclass */ }
  /** canvas สำหรับ export รูป */
  canvas(): HTMLCanvasElement | null { return this.el.querySelector('canvas'); }

  async exportPng(light: boolean) {
    const c = await this.renderForExport(light);
    if (!c) { this.ctx.toast('แผงนี้ไม่มีรูปให้บันทึก', true); return; }
    download(c.toDataURL('image/png'), `${(this.cfg.title ?? PANEL_TITLE[this.cfg.type]).replace(/[^\wก-๙]+/g, '_')}.png`);
  }

  /** รูปสำหรับ export (ค่าเริ่มต้น = canvas ของแผง + หัวเรื่อง) */
  async renderForExport(light: boolean): Promise<HTMLCanvasElement | null> {
    const src = this.canvas();
    if (!src) return null;
    return frame(src, this.el.querySelector('.ap-title')!.textContent ?? '', light);
  }

  destroy() { this.el.remove(); }

  protected topicSelect(kinds: TopicKind[], value: string | undefined, onPick: (t: string) => void, allowEmpty = false) {
    const sel = document.createElement('select');
    sel.className = 'ap-sel';
    const opts = this.ctx.src().topics().filter((t) => kinds.includes(kindOfType(t.type)));
    sel.innerHTML = (allowEmpty ? '<option value="">— ไม่ใช้ —</option>' : '') +
      opts.map((t) => `<option value="${esc(t.name)}"${t.name === value ? ' selected' : ''}>${esc(t.name)}</option>`).join('');
    if (!opts.length && !allowEmpty) sel.innerHTML = '<option value="">(ไม่มี topic ที่ใช้ได้)</option>';
    sel.addEventListener('change', () => onPick(sel.value));
    return sel;
  }
}

// ============================================================================ กราฟตามเวลา
export class PlotPanel extends Panel {
  private u: uPlot | null = null;
  private plotEl: HTMLElement;
  private chips: HTMLElement;
  private data: uPlot.AlignedData = [[]];
  private seq = 0;
  private reloadTimer: number | undefined;

  constructor(ctx: Ctx, cfg: PanelConfig) {
    super(ctx, { ...cfg, signals: cfg.signals ?? [] });
    this.chips = document.createElement('div');
    this.chips.className = 'chips';
    this.plotEl = document.createElement('div');
    this.plotEl.className = 'plot';
    this.body.append(this.chips, this.plotEl);
    const csvBtn = document.createElement('button');
    csvBtn.className = 'ap-btn'; csvBtn.textContent = '⬇'; csvBtn.title = 'export ข้อมูลของกราฟนี้';
    csvBtn.addEventListener('click', () => ctx.exportPanelData(this));
    this.tools.append(csvBtn);
    new ResizeObserver(() => this.resize()).observe(this.plotEl);
    this.renderChips();
  }

  get signals() { return this.cfg.signals!; }
  topics() { return [...new Set(this.signals.map((s) => s.topic))]; }

  addSignal(s: Signal) {
    if (this.signals.some((x) => sigKey(x) === sigKey(s))) return;
    this.signals.push(s);
    this.renderChips();
    this.ctx.changed();
    void this.reload();
  }

  private renderChips() {
    this.chips.innerHTML = this.signals.length
      ? this.signals.map((s, i) => `<span class="sig" style="--c:${this.ctx.colorOf(s)}" title="${esc(s.topic)}  ${esc(s.field)}">
          <i></i>${esc(shortSig(s))}<button data-i="${i}" title="เอาออก">×</button></span>`).join('')
      : '<span class="hint">คลิกฟิลด์ในแถบซ้ายเพื่อเพิ่มเส้นลงกราฟนี้ (แผงที่มีกรอบสว่าง = แผงที่เลือกอยู่)</span>';
    this.chips.querySelectorAll<HTMLButtonElement>('button[data-i]').forEach((b) => b.addEventListener('click', () => {
      this.signals.splice(Number(b.dataset.i), 1);
      this.renderChips(); this.ctx.changed(); void this.reload();
    }));
  }

  async reload() {
    const my = ++this.seq;
    const src = this.ctx.src();
    const view = this.ctx.view();
    const [a, b] = view ?? src.range();
    const width = Math.max(300, this.plotEl.clientWidth);
    const byTopic = new Map<string, string[]>();
    for (const s of this.signals) byTopic.set(s.topic, [...(byTopic.get(s.topic) ?? []), s.field]);
    let tables: uPlot.AlignedData[] = [];
    if (byTopic.size) {
      try {
        const res = await src.series([...byTopic.entries()], view ? a : null, view ? b : null, Math.round(width * 2));
        if (my !== this.seq) return;
        tables = res.map((r) => [r.t, ...byTopic.get(r.topic)!.map((f) => r.fields[f] ?? [])] as uPlot.AlignedData);
      } catch (e) {
        this.ctx.toast(`โหลดข้อมูลกราฟไม่ได้: ${(e as Error).message}`, true);
        return;
      }
    }
    // เรียงคอลัมน์ให้ตรงกับลำดับ signals (join รวมแกนเวลาของหลาย topic)
    const order: Signal[] = [];
    for (const [topic, fields] of byTopic) for (const f of fields) order.push({ topic, field: f });
    const joined: uPlot.AlignedData = tables.length === 0 ? [[]] : tables.length === 1 ? tables[0] : uPlot.join(tables);
    this.data = joined;
    this.build(order, [a, b]);
  }

  private build(order: Signal[], xr: [number, number]) {
    const w = Math.max(200, this.plotEl.clientWidth), h = Math.max(120, this.plotEl.clientHeight);
    const sameSeries = this.u && this.u.series.length - 1 === order.length &&
      order.every((s, i) => this.u!.series[i + 1].label === shortSig(s));
    if (this.u && sameSeries) {
      this.u.setData(this.data, false);
      this.u.setScale('x', { min: xr[0], max: xr[1] });
      return;
    }
    this.u?.destroy();
    const axisColor = css('--muted', '#8aa0c2'), grid = 'rgba(138,160,194,0.12)';
    this.u = new uPlot({
      width: w, height: h,
      scales: { x: { time: false, min: xr[0], max: xr[1] } },
      legend: { live: true },
      // ลากเลือกช่วง = ซูม (จัดการเองใน setSelect เพื่อให้ทุกกราฟซูมตามกัน และไม่สับสนกับการปรับสเกลอัตโนมัติ)
      cursor: { drag: { x: true, y: false, setScale: false }, sync: { key: 'analyzer' } },
      series: [{ label: 'เวลา', value: (_u, v) => (v == null ? '—' : fmtTime(v)) },
        ...order.map((s) => ({ label: shortSig(s), stroke: this.ctx.colorOf(s), width: 1.5, spanGaps: true,
          points: { show: false }, value: (_u: uPlot, v: number | null) => (v == null ? '—' : fmtNum(v)) }))],
      axes: [
        { stroke: axisColor, grid: { stroke: grid }, ticks: { stroke: grid }, values: (_u, vals) => vals.map((v) => fmtTime(v, false)) },
        { stroke: axisColor, grid: { stroke: grid }, ticks: { stroke: grid }, size: 60, values: (_u, vals) => vals.map(fmtNum) },
      ],
      hooks: {
        draw: [(u) => this.drawPlayhead(u)],
        setSelect: [(u) => {
          if (u.select.width < 4) return;
          const mn = u.posToVal(u.select.left, 'x'), mx = u.posToVal(u.select.left + u.select.width, 'x');
          u.setSelect({ left: 0, top: 0, width: 0, height: 0 }, false);
          // ซูมด้วยการลาก -> แจ้งแอปให้ทุกกราฟซูมตาม (linked axes) แล้วโหลดความละเอียดสูงขึ้น
          if (mx > mn) this.ctx.setView([mn, mx]);
        }],
      },
    }, this.data, this.plotEl);
    this.u.over.addEventListener('click', (e) => {
      if (!this.u) return;
      const t = this.u.posToVal(e.offsetX, 'x');
      if (Number.isFinite(t)) this.ctx.seek(t);
    });
    this.u.over.addEventListener('dblclick', () => this.ctx.setView(null));
  }

  private drawPlayhead(u: uPlot) {
    const t = this.ctx.time();
    const x = u.valToPos(t, 'x', true);
    const g = u.ctx;
    const sel = this.ctx.selection();
    if (sel) {
      const x0 = u.valToPos(sel[0], 'x', true), x1 = u.valToPos(sel[1], 'x', true);
      g.fillStyle = 'rgba(255,196,92,0.10)';
      g.fillRect(x0, u.bbox.top, x1 - x0, u.bbox.height);
    }
    if (x < u.bbox.left || x > u.bbox.left + u.bbox.width) return;
    g.save();
    g.strokeStyle = '#ff6b81'; g.lineWidth = 1.5 * devicePixelRatio;
    g.beginPath(); g.moveTo(x, u.bbox.top); g.lineTo(x, u.bbox.top + u.bbox.height); g.stroke();
    g.restore();
  }

  protected onTime() { this.u?.redraw(false, false); }

  /** โหมดเรียลไทม์: เลื่อนหน้าต่างเวลา + เติมข้อมูลใหม่ */
  liveRefresh() {
    window.clearTimeout(this.reloadTimer);
    void this.reload();
  }

  resize() {
    if (!this.u) return;
    this.u.setSize({ width: Math.max(200, this.plotEl.clientWidth), height: Math.max(120, this.plotEl.clientHeight) });
  }

  canvas() { return this.u?.ctx.canvas ?? null; }

  /** export รูปความละเอียดสูง (พื้นขาวสำหรับรายงานได้) — วาดกราฟใหม่นอกจอ */
  async renderForExport(light: boolean) {
    if (!this.u) return null;
    const W = 1600, H = 800;
    const host = document.createElement('div');
    host.style.cssText = 'position:fixed;left:-99999px;top:0;width:1600px;height:800px';
    document.body.append(host);
    const fg = light ? '#222' : '#c9d6ea', grid = light ? 'rgba(0,0,0,0.12)' : 'rgba(138,160,194,0.15)';
    const order = this.u.series.slice(1);
    const u = new uPlot({
      width: W, height: H - 80,
      scales: { x: { time: false, min: this.u.scales.x.min!, max: this.u.scales.x.max! } },
      legend: { show: false }, cursor: { show: false },
      series: [{}, ...order.map((s, i) => ({ label: s.label as string, stroke: light ? darken(this.colorAt(i)) : this.colorAt(i), width: 2, spanGaps: true, points: { show: false } }))],
      axes: [
        { stroke: fg, grid: { stroke: grid }, ticks: { stroke: grid }, font: '15px "Noto Sans Thai", sans-serif',
          label: 'เวลา (นาที:วินาที)', labelFont: '600 15px "Noto Sans Thai", sans-serif', values: (_u, v) => v.map((x) => fmtTime(x, false)) },
        { stroke: fg, grid: { stroke: grid }, ticks: { stroke: grid }, size: 80, font: '15px "Noto Sans Thai", sans-serif', values: (_u, v) => v.map(fmtNum) },
      ],
    }, this.data, host);
    await new Promise((r) => requestAnimationFrame(r));
    const out = document.createElement('canvas');
    out.width = W; out.height = H;
    const g = out.getContext('2d')!;
    g.fillStyle = light ? '#ffffff' : '#0b1426'; g.fillRect(0, 0, W, H);
    g.drawImage(u.ctx.canvas, 0, 70);
    g.fillStyle = fg; g.font = '600 20px "Noto Sans Thai", sans-serif';
    g.fillText(this.ctx.src().label, 16, 28);
    // legend
    let x = 16;
    g.font = '15px "Noto Sans Thai", sans-serif';
    order.forEach((s, i) => {
      g.fillStyle = light ? darken(this.colorAt(i)) : this.colorAt(i);
      g.fillRect(x, 46, 22, 4);
      g.fillStyle = fg;
      const label = String(s.label);
      g.fillText(label, x + 28, 54);
      x += g.measureText(label).width + 52;
    });
    u.destroy(); host.remove();
    return out;
  }

  private colorAt(i: number) { return this.ctx.colorOf(this.signals[i] ?? { topic: '', field: String(i) }); }
  destroy() { this.u?.destroy(); super.destroy(); }
}

// ============================================================================ XY / เส้นทาง
export class XYPanel extends Panel {
  private cv = document.createElement('canvas');
  private xs: number[] = []; private ys: number[] = []; private ts: number[] = []; private yaws: number[] = [];
  private viewBox: { cx: number; cy: number; scale: number } | null = null;
  private drag: { x: number; y: number; cx: number; cy: number } | null = null;

  constructor(ctx: Ctx, cfg: PanelConfig) {
    super(ctx, cfg);
    this.body.append(this.cv);
    this.cv.className = 'cv';
    new ResizeObserver(() => this.draw()).observe(this.body);
    this.cv.addEventListener('wheel', (e) => {
      e.preventDefault();
      const vb = this.vb(); vb.scale *= e.deltaY < 0 ? 1.15 : 1 / 1.15; this.viewBox = vb; this.draw();
    }, { passive: false });
    this.cv.addEventListener('pointerdown', (e) => { const vb = this.vb(); this.drag = { x: e.clientX, y: e.clientY, cx: vb.cx, cy: vb.cy }; this.cv.setPointerCapture(e.pointerId); });
    this.cv.addEventListener('pointermove', (e) => {
      if (!this.drag) return;
      const vb = this.vb();
      vb.cx = this.drag.cx - (e.clientX - this.drag.x) / vb.scale; vb.cy = this.drag.cy + (e.clientY - this.drag.y) / vb.scale;
      this.viewBox = vb; this.draw();
    });
    this.cv.addEventListener('pointerup', () => { this.drag = null; });
    this.cv.addEventListener('dblclick', () => { this.viewBox = null; this.draw(); });
    this.buildTools();
  }

  private async buildTools() {
    this.tools.innerHTML = '';
    const sel = this.topicSelect(['numeric'], this.cfg.topic, async (t) => {
      this.cfg.topic = t; this.cfg.x = this.cfg.y = this.cfg.yaw = undefined;
      await this.autoFields(); this.ctx.changed(); void this.buildTools(); void this.reload();
    });
    this.tools.append(sel);
    if (!this.cfg.topic) return;
    try {
      const f = await this.ctx.src().fields(this.cfg.topic);
      const paths = f.fields.map((x) => x.path);
      const mk = (key: 'x' | 'y' | 'yaw', label: string) => {
        const s = document.createElement('select'); s.className = 'ap-sel small'; s.title = label;
        s.innerHTML = (key === 'yaw' ? '<option value="">ไม่มีทิศ</option>' : '') +
          paths.map((p) => `<option${p === this.cfg[key] ? ' selected' : ''}>${esc(p)}</option>`).join('');
        s.addEventListener('change', () => { this.cfg[key] = s.value || undefined; this.ctx.changed(); void this.reload(); });
        return s;
      };
      this.tools.append(mk('x', 'แกน X'), mk('y', 'แกน Y'), mk('yaw', 'ทิศ (องศา)'));
    } catch { /* topic ยังไม่มีข้อมูล */ }
  }

  /** เลือก x/y/yaw ให้อัตโนมัติ (pose.pose.position.x ...) */
  async autoFields() {
    if (!this.cfg.topic) return;
    const f = await this.ctx.src().fields(this.cfg.topic).catch(() => null);
    if (!f) return;
    const paths = f.fields.map((x) => x.path);
    const find = (re: RegExp) => paths.find((p) => re.test(p));
    this.cfg.x ??= find(/position\.x$/) ?? find(/(^|\.)x$/) ?? paths[0];
    this.cfg.y ??= find(/position\.y$/) ?? find(/(^|\.)y$/) ?? paths[1];
    this.cfg.yaw ??= find(/orientation\.yaw_deg$/) ?? find(/yaw_deg$/);
  }

  topics() { return this.cfg.topic ? [this.cfg.topic] : []; }

  async reload() {
    if (!this.cfg.topic) { this.draw(); return; }
    if (!this.cfg.x || !this.cfg.y) { await this.autoFields(); void this.buildTools(); }
    const fields = [this.cfg.x!, this.cfg.y!, ...(this.cfg.yaw ? [this.cfg.yaw] : [])];
    try {
      const [r] = await this.ctx.src().series([[this.cfg.topic, fields]], null, null, 6000);
      const ok = r.t.map((_, i) => r.fields[fields[0]][i] != null && r.fields[fields[1]][i] != null);
      this.ts = r.t.filter((_, i) => ok[i]);
      this.xs = r.fields[fields[0]].filter((_, i) => ok[i]) as number[];
      this.ys = r.fields[fields[1]].filter((_, i) => ok[i]) as number[];
      this.yaws = this.cfg.yaw ? (r.fields[this.cfg.yaw].filter((_, i) => ok[i]) as number[]) : [];
    } catch (e) { this.ctx.toast(`XY: ${(e as Error).message}`, true); }
    this.draw();
  }

  protected onTime() { this.draw(); }

  /** LIVE: โหลดเส้นทางใหม่ทุก ~1 วินาที (ไม่รีเซ็ตมุมมองที่ผู้ใช้ซูมไว้) */
  private lastLive = 0;
  liveRefresh() {
    const now = performance.now();
    if (now - this.lastLive < 1000) return;
    this.lastLive = now;
    void this.reload();
  }

  private fit() {
    if (!this.xs.length) return { cx: 0, cy: 0, scale: 50 };
    const x0 = Math.min(...this.xs), x1 = Math.max(...this.xs), y0 = Math.min(...this.ys), y1 = Math.max(...this.ys);
    const w = this.cv.clientWidth || 300, h = this.cv.clientHeight || 200;
    const span = Math.max(x1 - x0, y1 - y0, 0.5);
    return { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, scale: Math.min(w, h) * 0.85 / span };
  }
  private vb() { return this.viewBox ?? this.fit(); }

  private draw() {
    const g = setupCanvas(this.cv);
    if (!g) return;
    const w = this.cv.clientWidth, h = this.cv.clientHeight;
    const vb = this.vb();
    const X = (x: number) => w / 2 + (x - vb.cx) * vb.scale, Y = (y: number) => h / 2 - (y - vb.cy) * vb.scale;
    drawGrid(g, w, h, vb.scale, X, Y, vb);
    if (!this.xs.length) { emptyNote(g, w, h, this.cfg.topic ? 'ไม่มีข้อมูล' : 'เลือก topic ที่มีตำแหน่ง เช่น /odom'); return; }
    const t = this.ctx.time();
    let k = this.ts.findIndex((v) => v > t); if (k < 0) k = this.ts.length;
    g.lineWidth = 2; g.strokeStyle = 'rgba(138,160,194,0.35)';
    poly(g, this.xs, this.ys, X, Y, 0, this.xs.length);
    g.strokeStyle = css('--teal', '#2ee6c8'); g.lineWidth = 2.5;
    poly(g, this.xs, this.ys, X, Y, 0, k);
    dot(g, X(this.xs[0]), Y(this.ys[0]), 5, '#7dffb2');
    dot(g, X(this.xs[this.xs.length - 1]), Y(this.ys[this.ys.length - 1]), 5, '#ff6b81');
    const i = Math.max(0, Math.min(this.xs.length - 1, k - 1));
    const px = X(this.xs[i]), py = Y(this.ys[i]);
    const yaw = this.yaws.length ? (this.yaws[i] * Math.PI) / 180 : null;
    robotMarker(g, px, py, yaw);
    g.fillStyle = css('--text', '#e9f2ff'); g.font = '12px "Noto Sans Thai", sans-serif';
    g.fillText(`x ${this.xs[i].toFixed(3)}  y ${this.ys[i].toFixed(3)}${yaw !== null ? `  θ ${this.yaws[i].toFixed(1)}°` : ''}`, 8, h - 10);
  }
}

// ============================================================================ ไลดาร์
export class ScanPanel extends Panel {
  private cv = document.createElement('canvas');
  private scan: ScanData | null = null;
  private busy = false; private pend: number | null = null;
  private zoom = 1;

  constructor(ctx: Ctx, cfg: PanelConfig) {
    super(ctx, cfg);
    this.cv.className = 'cv';
    this.body.append(this.cv);
    new ResizeObserver(() => this.draw()).observe(this.body);
    this.cv.addEventListener('wheel', (e) => { e.preventDefault(); this.zoom *= e.deltaY < 0 ? 1.2 : 1 / 1.2; this.draw(); }, { passive: false });
    this.tools.append(this.topicSelect(['scan'], cfg.topic, (t) => { this.cfg.topic = t; this.ctx.changed(); void this.reload(); }));
  }
  topics() { return this.cfg.topic ? [this.cfg.topic] : []; }
  reload() { this.fetch(this.ctx.time()); }
  protected onTime(t: number) { this.fetch(t); }

  private fetch(t: number) {
    if (!this.cfg.topic) { this.draw(); return; }
    if (this.busy) { this.pend = t; return; }
    this.busy = true;
    this.ctx.src().scan(this.cfg.topic, t).then((s) => { this.scan = s; this.draw(); })
      .catch(() => undefined).finally(() => {
        this.busy = false;
        if (this.pend !== null) { const p = this.pend; this.pend = null; this.fetch(p); }
      });
  }

  private draw() {
    const g = setupCanvas(this.cv);
    if (!g) return;
    const w = this.cv.clientWidth, h = this.cv.clientHeight;
    const s = this.scan;
    if (!s) { emptyNote(g, w, h, this.cfg.topic ? 'ไม่มีข้อมูลไลดาร์' : 'เลือก topic ไลดาร์'); return; }
    const vals = s.ranges.filter((r): r is number => r !== null && Number.isFinite(r) && r >= s.range_min && r <= s.range_max);
    const rmax = Math.min(s.range_max, Math.max(2, ...vals.map((r) => Math.min(r, 8))));
    const sc = (Math.min(w, h) / 2 - 16) / rmax * this.zoom, cx = w / 2, cy = h / 2;
    g.strokeStyle = 'rgba(138,160,194,0.18)'; g.fillStyle = 'rgba(138,160,194,0.6)'; g.font = '11px sans-serif';
    for (let r = 0.5; r <= rmax / this.zoom * 1.5; r += r < 2 ? 0.5 : 1) {
      g.beginPath(); g.arc(cx, cy, r * sc, 0, Math.PI * 2); g.stroke();
      g.fillText(`${r} m`, cx + r * sc * 0.71 + 2, cy - r * sc * 0.71);
    }
    g.beginPath(); g.moveTo(cx, cy); g.lineTo(cx, cy - 30); g.strokeStyle = '#ff6b81'; g.stroke();   // ด้านหน้า (+x) ชี้ขึ้น
    let nearest = Infinity, na = 0;
    s.ranges.forEach((r, i) => {
      if (r === null || !Number.isFinite(r) || r < s.range_min || r > s.range_max) return;
      const a = s.angle_min + i * s.angle_increment;
      const x = cx - Math.sin(a) * r * sc, y = cy - Math.cos(a) * r * sc;
      g.fillStyle = r < 0.3 ? '#ff3b4a' : r < 0.8 ? '#ffb347' : '#2ee6c8';
      g.fillRect(x - 1.5, y - 1.5, 3, 3);
      if (r < nearest) { nearest = r; na = a; }
    });
    robotMarker(g, cx, cy, Math.PI / 2);
    g.fillStyle = css('--text', '#e9f2ff'); g.font = '12px "Noto Sans Thai", sans-serif';
    g.fillText(`${fmtTime(s.t)} · ${vals.length}/${s.ranges.length} จุด${Number.isFinite(nearest) ? ` · ใกล้สุด ${nearest.toFixed(2)} m @ ${(na * 180 / Math.PI).toFixed(0)}°` : ''}`, 8, h - 10);
  }
}

// ============================================================================ ภาพ
export class ImagePanel extends Panel {
  private img = document.createElement('img');
  private note = document.createElement('div');
  private lastUrl = '';
  private loading = false; private pend: number | null = null;

  constructor(ctx: Ctx, cfg: PanelConfig) {
    super(ctx, cfg);
    this.img.className = 'img'; this.img.decoding = 'async';
    this.note.className = 'note';
    this.body.append(this.img, this.note);
    this.img.addEventListener('load', () => this.done());
    this.img.addEventListener('error', () => { this.note.textContent = 'โหลดภาพไม่ได้'; this.done(); });
    this.tools.append(this.topicSelect(['image'], cfg.topic, (t) => { this.cfg.topic = t; this.ctx.changed(); void this.reload(); }));
  }
  topics() { return this.cfg.topic ? [this.cfg.topic] : []; }
  reload() { this.lastUrl = ''; this.fetch(this.ctx.time()); }
  protected onTime(t: number) { this.fetch(t); }
  private done() { this.loading = false; if (this.pend !== null) { const p = this.pend; this.pend = null; this.fetch(p); } }
  private fetch(t: number) {
    if (!this.cfg.topic) { this.note.textContent = 'เลือก topic ภาพ'; return; }
    const url = this.ctx.src().imageUrl(this.cfg.topic, t);
    if (!url) { this.note.textContent = 'โหมดเรียลไทม์แสดงได้เฉพาะกล้องหลัก (/image_raw)'; return; }
    if (url === this.lastUrl) return;
    if (this.loading) { this.pend = t; return; }
    this.loading = true; this.lastUrl = url;
    this.note.textContent = `${this.cfg.topic} · ${fmtTime(t)}`;
    this.img.src = url;
  }
  canvas() {
    if (!this.img.naturalWidth) return null;
    const c = document.createElement('canvas');
    c.width = this.img.naturalWidth; c.height = this.img.naturalHeight;
    c.getContext('2d')!.drawImage(this.img, 0, 0);
    return c;
  }
}

// ============================================================================ แผนที่
export class MapPanel extends Panel {
  private cv = document.createElement('canvas');
  private map: MapData | null = null; private mapImg: HTMLImageElement | null = null; private mapT = -1e9;
  private pose: { t: number[]; x: number[]; y: number[]; yaw: number[] } | null = null;
  private plan: [number, number][] = [];
  private busy = false;

  constructor(ctx: Ctx, cfg: PanelConfig) {
    super(ctx, cfg);
    this.cv.className = 'cv';
    this.body.append(this.cv);
    new ResizeObserver(() => this.draw()).observe(this.body);
    this.buildTools();
  }
  private buildTools() {
    this.tools.innerHTML = '';
    const m = this.topicSelect(['map'], this.cfg.topic, (t) => { this.cfg.topic = t; this.mapT = -1e9; this.ctx.changed(); void this.reload(); });
    m.title = 'แผนที่';
    const p = this.topicSelect(['numeric'], this.cfg.pose, (t) => { this.cfg.pose = t || undefined; this.ctx.changed(); void this.reload(); }, true);
    p.title = 'ตำแหน่งหุ่น (เฟรมเดียวกับแผนที่ เช่น /amcl_pose)';
    const pl = this.topicSelect(['path'], this.cfg.plan, (t) => { this.cfg.plan = t || undefined; this.ctx.changed(); void this.reload(); }, true);
    pl.title = 'เส้นทางที่วางแผน';
    this.tools.append(m, p, pl);
  }
  topics() { return [this.cfg.topic, this.cfg.pose, this.cfg.plan].filter(Boolean) as string[]; }

  async reload() {
    this.mapT = -1e9;
    if (this.cfg.pose) {
      try {
        const f = await this.ctx.src().fields(this.cfg.pose);
        const paths = f.fields.map((x) => x.path);
        const fx = paths.find((q) => /position\.x$/.test(q)), fy = paths.find((q) => /position\.y$/.test(q));
        const fyaw = paths.find((q) => /orientation\.yaw_deg$/.test(q));
        if (fx && fy) {
          const [r] = await this.ctx.src().series([[this.cfg.pose, [fx, fy, ...(fyaw ? [fyaw] : [])]]], null, null, 6000);
          const ok = r.t.map((_, i) => r.fields[fx][i] != null);
          this.pose = { t: r.t.filter((_, i) => ok[i]), x: r.fields[fx].filter((_, i) => ok[i]) as number[],
            y: r.fields[fy].filter((_, i) => ok[i]) as number[], yaw: fyaw ? (r.fields[fyaw].filter((_, i) => ok[i]) as number[]) : [] };
        }
      } catch { this.pose = null; }
    } else this.pose = null;
    this.onTime(this.ctx.time());
  }

  protected onTime(t: number) {
    // แผนที่เปลี่ยนไม่บ่อย: โหลดใหม่เมื่อเวลาห่างจากครั้งก่อน > 2 วินาที (หรือ live ทุก 3 วินาที)
    if (this.cfg.topic && !this.busy && Math.abs(t - this.mapT) > (this.ctx.live() ? 3 : 2)) {
      this.busy = true; this.mapT = t;
      const src = this.ctx.src();
      Promise.all([src.map(this.cfg.topic, t), this.cfg.plan ? src.path(this.cfg.plan, t) : Promise.resolve(null)])
        .then(([m, p]) => {
          this.plan = p?.xy ?? [];
          if (!m) { this.map = null; this.draw(); return; }
          const im = new Image();
          im.onload = () => { this.map = m; this.mapImg = im; this.draw(); };
          im.src = `data:image/png;base64,${m.png}`;
        }).catch(() => undefined).finally(() => { this.busy = false; });
    }
    this.draw();
  }

  private draw() {
    const g = setupCanvas(this.cv);
    if (!g) return;
    const w = this.cv.clientWidth, h = this.cv.clientHeight;
    const m = this.map;
    if (!m || !this.mapImg) { emptyNote(g, w, h, this.cfg.topic ? 'กำลังโหลดแผนที่…' : 'เลือก topic แผนที่ (OccupancyGrid)'); return; }
    const mw = m.width * m.resolution, mh = m.height * m.resolution;
    const sc = Math.min(w / mw, h / mh) * 0.95;
    const ox = (w - mw * sc) / 2, oy = (h - mh * sc) / 2;
    g.imageSmoothingEnabled = false;
    g.drawImage(this.mapImg, ox, oy, mw * sc, mh * sc);
    const X = (x: number) => ox + (x - m.origin[0]) * sc, Y = (y: number) => oy + mh * sc - (y - m.origin[1]) * sc;
    if (this.plan.length) { g.strokeStyle = '#b28cff'; g.lineWidth = 2; poly(g, this.plan.map((p) => p[0]), this.plan.map((p) => p[1]), X, Y, 0, this.plan.length); }
    const p = this.pose;
    if (p && p.t.length) {
      const t = this.ctx.time();
      let k = p.t.findIndex((v) => v > t); if (k < 0) k = p.t.length;
      g.strokeStyle = css('--teal', '#2ee6c8'); g.lineWidth = 2;
      poly(g, p.x, p.y, X, Y, 0, k);
      const i = Math.max(0, k - 1);
      robotMarker(g, X(p.x[i]), Y(p.y[i]), p.yaw.length ? (p.yaw[i] * Math.PI) / 180 : null);
    }
    g.fillStyle = css('--text', '#e9f2ff'); g.font = '12px "Noto Sans Thai", sans-serif';
    g.fillText(`${m.width}×${m.height} · ${m.resolution.toFixed(3)} m/ช่อง · ${fmtTime(m.t)}`, 8, h - 10);
  }
}

// ============================================================================ ข้อความดิบ
export class MsgPanel extends Panel {
  private view = document.createElement('div');
  private busy = false; private pend: number | null = null;
  private open = new Set<string>(['']);

  constructor(ctx: Ctx, cfg: PanelConfig) {
    super(ctx, cfg);
    this.view.className = 'msgview';
    this.body.append(this.view);
    this.tools.append(this.topicSelect(['numeric', 'events', 'scan', 'map', 'path', 'image'], cfg.topic, (t) => {
      this.cfg.topic = t; this.ctx.changed(); void this.reload();
    }));
    this.view.addEventListener('toggle', (e) => {
      const d = e.target as HTMLDetailsElement;
      const k = d.dataset.k ?? '';
      if (d.open) this.open.add(k); else this.open.delete(k);
    }, true);
  }
  topics() { return this.cfg.topic ? [this.cfg.topic] : []; }
  reload() { this.fetch(this.ctx.time()); }
  protected onTime(t: number) { this.fetch(t); }
  private fetch(t: number) {
    if (!this.cfg.topic) { this.view.innerHTML = '<p class="hint">เลือก topic</p>'; return; }
    if (this.busy) { this.pend = t; return; }
    this.busy = true;
    this.ctx.src().message(this.cfg.topic, t).then((d) => {
      this.view.innerHTML = d ? `<div class="msgmeta">${esc(d.type)} · ${fmtTime(d.t)}</div>${this.tree(d.msg, '')}` : '<p class="hint">ไม่มีข้อความ</p>';
    }).catch((e) => { this.view.innerHTML = `<p class="hint">${esc(String(e.message ?? e))}</p>`; })
      .finally(() => { this.busy = false; if (this.pend !== null) { const p = this.pend; this.pend = null; this.fetch(p); } });
  }
  private tree(v: unknown, key: string): string {
    if (v && typeof v === 'object') {
      const o = v as Record<string, unknown>;
      if ('__len__' in o) return `<span class="num">[${o.__len__} ค่า]</span> ${this.tree(o.head, key + '.head')}`;
      const entries = Array.isArray(v) ? v.map((x, i) => [String(i), x] as const) : Object.entries(o);
      if (!entries.length) return '<span class="num">{}</span>';
      const inner = entries.map(([k, x]) => {
        const kk = `${key}.${k}`;
        return x && typeof x === 'object'
          ? `<details data-k="${esc(kk)}"${this.open.has(kk) || entries.length < 6 ? ' open' : ''}><summary>${esc(k)}</summary>${this.tree(x, kk)}</details>`
          : `<div class="kv"><span>${esc(k)}</span>${this.leaf(x)}</div>`;
      }).join('');
      return `<div class="obj">${inner}</div>`;
    }
    return this.leaf(v);
  }
  private leaf(x: unknown) {
    if (typeof x === 'number') return `<b class="num">${Number.isInteger(x) ? x : fmtNum(x)}</b>`;
    if (typeof x === 'string') return `<b class="str">"${esc(x)}"</b>`;
    return `<b class="num">${esc(String(x))}</b>`;
  }
  canvas() { return null; }
}

// ============================================================================ log / เหตุการณ์
export class LogPanel extends Panel {
  private list = document.createElement('div');
  private filter = document.createElement('input');
  private items: EventItem[] = [];
  private curIdx = -1;

  constructor(ctx: Ctx, cfg: PanelConfig) {
    super(ctx, { ...cfg, topics: cfg.topics ?? [] });
    this.list.className = 'loglist';
    this.filter.className = 'ap-in'; this.filter.placeholder = 'ค้นหา…';
    this.filter.addEventListener('input', () => this.render());
    const pick = document.createElement('button');
    pick.className = 'ap-btn'; pick.textContent = '⚙'; pick.title = 'เลือก topic';
    pick.addEventListener('click', () => this.choose());
    this.tools.append(this.filter, pick);
    this.body.append(this.list);
    this.list.addEventListener('click', (e) => {
      const row = (e.target as HTMLElement).closest<HTMLElement>('[data-t]');
      if (row) this.ctx.seek(Number(row.dataset.t));
    });
  }
  private choose() {
    const evTopics = this.ctx.src().topics().filter((t) => kindOfType(t.type) === 'events').map((t) => t.name);
    const cur = new Set(this.cfg.topics);
    const box = document.createElement('div');
    box.className = 'popover';
    box.innerHTML = evTopics.map((t) => `<label><input type="checkbox" value="${esc(t)}"${cur.has(t) ? ' checked' : ''}> ${esc(t)}</label>`).join('') || '<p>ไม่มี topic ข้อความ</p>';
    box.addEventListener('change', () => {
      this.cfg.topics = [...box.querySelectorAll<HTMLInputElement>('input:checked')].map((i) => i.value);
      this.ctx.changed(); void this.reload();
    });
    this.head.append(box);
    const close = (e: PointerEvent) => { if (!box.contains(e.target as Node)) { box.remove(); document.removeEventListener('pointerdown', close, true); } };
    window.setTimeout(() => document.addEventListener('pointerdown', close, true));
  }
  topics() { return this.cfg.topics!; }
  async reload() {
    const all = await Promise.all(this.cfg.topics!.map((t) => this.ctx.src().events(t).catch(() => [] as EventItem[])));
    this.items = all.flat().sort((a, b) => a.t - b.t);
    this.render();
  }
  private render() {
    const q = this.filter.value.trim().toLowerCase();
    const items = q ? this.items.filter((e) => e.text.toLowerCase().includes(q) || (e.name ?? '').toLowerCase().includes(q)) : this.items;
    this.list.innerHTML = items.length ? items.slice(-2000).map((e) =>
      `<div class="ev lv-${(e.level ?? 'INFO').toLowerCase()}" data-t="${e.t}"><span class="et">${fmtTime(e.t)}</span>` +
      `<span class="es">${esc((e.topic ?? '').replace(/^\//, ''))}${e.name ? ' · ' + esc(e.name) : ''}</span><span class="ex">${esc(e.text)}</span></div>`).join('')
      : `<p class="hint">${this.cfg.topics!.length ? 'ไม่มีข้อความ' : 'กด ⚙ เพื่อเลือก topic ข้อความ (เช่น /rosout, /voice/text)'}</p>`;
    this.curIdx = -1;
    this.onTime(this.ctx.time());
  }
  protected onTime(t: number) {
    const rows = this.list.querySelectorAll<HTMLElement>('.ev');
    let k = -1;
    rows.forEach((r, i) => { if (Number(r.dataset.t) <= t) k = i; });
    if (k === this.curIdx) return;
    rows[this.curIdx]?.classList.remove('cur');
    rows[k]?.classList.add('cur');
    this.curIdx = k;
    if (k >= 0) {
      // เลื่อนเฉพาะรายการ (scrollIntoView จะเลื่อนทั้งหน้าไปด้วย)
      const r = rows[k], L = this.list;
      if (r.offsetTop < L.scrollTop) L.scrollTop = r.offsetTop - 4;
      else if (r.offsetTop + r.offsetHeight > L.scrollTop + L.clientHeight) L.scrollTop = r.offsetTop + r.offsetHeight - L.clientHeight + 4;
    }
  }
  liveRefresh() { void this.reload(); }
  canvas() { return null; }
}

// ============================================================================ สถิติ
export class StatsPanel extends Panel {
  private table = document.createElement('div');
  constructor(ctx: Ctx, cfg: PanelConfig) {
    super(ctx, cfg);
    this.table.className = 'stats';
    this.body.append(this.table);
  }
  topics() { return [...new Set(this.ctx.plotSignals().map((s) => s.topic))]; }
  async reload() {
    const sigs = this.ctx.plotSignals();
    if (!sigs.length) { this.table.innerHTML = '<p class="hint">เพิ่มเส้นลงกราฟก่อน แผงนี้จะคำนวณสถิติของทุกเส้นในช่วงที่เลือก (Shift+ลากบนแถบเวลา) หรือทั้งหมด</p>'; return; }
    const sel = this.ctx.selection();
    const byTopic = new Map<string, string[]>();
    for (const s of sigs) byTopic.set(s.topic, [...(byTopic.get(s.topic) ?? []), s.field]);
    try {
      const res = await this.ctx.src().series([...byTopic.entries()], sel?.[0] ?? null, sel?.[1] ?? null, 1_000_000);
      const rows: string[] = [];
      for (const r of res) {
        for (const f of byTopic.get(r.topic)!) {
          const v = (r.fields[f] ?? []).filter((x): x is number => x !== null);
          const n = v.length;
          if (!n) continue;
          let mn = Infinity, mx = -Infinity, s = 0, s2 = 0;
          for (const x of v) { if (x < mn) mn = x; if (x > mx) mx = x; s += x; s2 += x * x; }
          const mean = s / n, std = Math.sqrt(Math.max(0, s2 / n - mean * mean)), rms = Math.sqrt(s2 / n);
          rows.push(`<tr><td><i style="background:${this.ctx.colorOf({ topic: r.topic, field: f })}"></i>${esc(shortSig({ topic: r.topic, field: f }))}</td>` +
            `<td>${n}</td><td>${fmtNum(mn)}</td><td>${fmtNum(mx)}</td><td>${fmtNum(mean)}</td><td>${fmtNum(std)}</td><td>${fmtNum(rms)}</td><td>${fmtNum(v[n - 1] - v[0])}</td></tr>`);
        }
      }
      this.table.innerHTML = `<div class="msgmeta">${sel ? `ช่วง ${fmtTime(sel[0])} – ${fmtTime(sel[1])}` : 'ทั้งไฟล์'}</div>
        <table><thead><tr><th>สัญญาณ</th><th>n</th><th>min</th><th>max</th><th>mean</th><th>std</th><th>RMS</th><th>Δ</th></tr></thead><tbody>${rows.join('')}</tbody></table>`;
    } catch (e) { this.table.innerHTML = `<p class="hint">${esc((e as Error).message)}</p>`; }
  }
  liveRefresh() { void this.reload(); }
  canvas() { return null; }
}

export function createPanel(ctx: Ctx, cfg: PanelConfig): Panel {
  switch (cfg.type) {
    case 'plot': return new PlotPanel(ctx, cfg);
    case 'xy': return new XYPanel(ctx, cfg);
    case 'scan': return new ScanPanel(ctx, cfg);
    case 'image': return new ImagePanel(ctx, cfg);
    case 'map': return new MapPanel(ctx, cfg);
    case 'msg': return new MsgPanel(ctx, cfg);
    case 'log': return new LogPanel(ctx, cfg);
    case 'stats': return new StatsPanel(ctx, cfg);
  }
}

// ============================================================================ helpers
export function shortSig(s: Signal) {
  const f = s.field.replace(/^pose\.pose\./, 'pose.').replace(/^twist\.twist\./, 'twist.');
  return `${s.topic.replace(/^\//, '')} › ${f}`;
}

export function fmtNum(v: number) {
  if (!Number.isFinite(v)) return String(v);
  const a = Math.abs(v);
  if (a !== 0 && (a < 1e-3 || a >= 1e6)) return v.toExponential(3);
  return Number(v.toPrecision(5)).toString();
}

export function download(url: string, name: string) {
  const a = document.createElement('a');
  a.href = url; a.download = name;
  document.body.append(a); a.click(); a.remove();
}

function setupCanvas(c: HTMLCanvasElement) {
  const w = c.clientWidth, h = c.clientHeight, dpr = window.devicePixelRatio || 1;
  if (!w || !h) return null;
  if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
  const g = c.getContext('2d')!;
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  g.fillStyle = '#07101f'; g.fillRect(0, 0, w, h);
  return g;
}

function emptyNote(g: CanvasRenderingContext2D, w: number, h: number, text: string) {
  g.fillStyle = 'rgba(138,160,194,0.8)'; g.font = '13px "Noto Sans Thai", sans-serif'; g.textAlign = 'center';
  g.fillText(text, w / 2, h / 2); g.textAlign = 'left';
}

function drawGrid(g: CanvasRenderingContext2D, w: number, h: number, scale: number, X: (x: number) => number, Y: (y: number) => number,
  vb: { cx: number; cy: number; scale: number }) {
  const stepM = [0.1, 0.25, 0.5, 1, 2, 5, 10, 20, 50].find((s) => s * scale > 50) ?? 100;
  const x0 = vb.cx - w / 2 / scale, x1 = vb.cx + w / 2 / scale, y0 = vb.cy - h / 2 / scale, y1 = vb.cy + h / 2 / scale;
  g.strokeStyle = 'rgba(138,160,194,0.12)'; g.lineWidth = 1; g.fillStyle = 'rgba(138,160,194,0.55)'; g.font = '10px sans-serif';
  for (let x = Math.ceil(x0 / stepM) * stepM; x <= x1; x += stepM) { g.beginPath(); g.moveTo(X(x), 0); g.lineTo(X(x), h); g.stroke(); g.fillText(`${+x.toFixed(2)}`, X(x) + 2, h - 22); }
  for (let y = Math.ceil(y0 / stepM) * stepM; y <= y1; y += stepM) { g.beginPath(); g.moveTo(0, Y(y)); g.lineTo(w, Y(y)); g.stroke(); g.fillText(`${+y.toFixed(2)}`, 2, Y(y) - 2); }
  g.strokeStyle = 'rgba(255,107,129,0.35)'; g.beginPath(); g.moveTo(X(0), 0); g.lineTo(X(0), h); g.moveTo(0, Y(0)); g.lineTo(w, Y(0)); g.stroke();
  g.fillText(`ช่องละ ${stepM} m`, w - 80, 14);
}

function poly(g: CanvasRenderingContext2D, xs: number[], ys: number[], X: (x: number) => number, Y: (y: number) => number, a: number, b: number) {
  if (b - a < 2) return;
  g.beginPath(); g.moveTo(X(xs[a]), Y(ys[a]));
  for (let i = a + 1; i < b; i++) g.lineTo(X(xs[i]), Y(ys[i]));
  g.stroke();
}

function dot(g: CanvasRenderingContext2D, x: number, y: number, r: number, c: string) {
  g.fillStyle = c; g.beginPath(); g.arc(x, y, r, 0, Math.PI * 2); g.fill();
}

/** หุ่น: วงกลม + ลูกศรทิศ (yaw เรเดียน, 0 = แกน +x ไปทางขวาของจอ) */
function robotMarker(g: CanvasRenderingContext2D, x: number, y: number, yaw: number | null) {
  dot(g, x, y, 7, '#ff6b81');
  g.strokeStyle = '#fff'; g.lineWidth = 2; g.beginPath(); g.arc(x, y, 7, 0, Math.PI * 2); g.stroke();
  if (yaw === null) return;
  g.beginPath(); g.moveTo(x, y); g.lineTo(x + Math.cos(yaw) * 18, y - Math.sin(yaw) * 18); g.stroke();
}

function frame(src: HTMLCanvasElement, title: string, light: boolean) {
  const out = document.createElement('canvas');
  out.width = src.width; out.height = src.height + 40;
  const g = out.getContext('2d')!;
  g.fillStyle = light ? '#fff' : '#0b1426'; g.fillRect(0, 0, out.width, out.height);
  g.drawImage(src, 0, 40);
  g.fillStyle = light ? '#222' : '#c9d6ea'; g.font = '600 18px "Noto Sans Thai", sans-serif';
  g.fillText(title, 12, 27);
  return out;
}

/** สีเข้มขึ้นสำหรับพื้นขาว */
function darken(hex: string) {
  const n = parseInt(hex.slice(1), 16);
  const f = (v: number) => Math.round(v * 0.72).toString(16).padStart(2, '0');
  return `#${f((n >> 16) & 255)}${f((n >> 8) & 255)}${f(n & 255)}`;
}

export { PALETTE };
