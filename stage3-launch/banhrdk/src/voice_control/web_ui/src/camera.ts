// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// การ์ดกล้องทางซ้าย: MJPEG จาก web_server (/camera.mjpg) + สถานะจาก /camera/status
const $ = (id: string) => document.getElementById(id)!;

export interface YoloDet {
  cls: number; name: string; th: string; conf: number; box: [number, number, number, number];
  /** ระยะจากกล้อง (m) — มีเมื่อ YOLO รันบน RDK X5 (lidar = แม่น, size = ประมาณจากขนาด) */
  dist?: number | null; dist_src?: 'lidar' | 'size' | null; bearing?: number;
}
/** "1.85 ม." (lidar) / "≈2 ม." (ประมาณ) */
export const fmtDist = (d: YoloDet) =>
  d.dist == null ? '' : d.dist_src === 'lidar' ? `${d.dist.toFixed(2)} ม.` : `≈${d.dist.toFixed(1)} ม.`;
export interface YoloResult { stamp: number; w: number; h: number; ms: number; dets: YoloDet[] }

interface CamStatus { topic: string; fps: number; age: number | null; live: boolean; viewers: number; format: string }

export class CameraCard {
  private card = $('camera');
  private img = $('cam-img') as HTMLImageElement;
  private empty = $('cam-empty');
  private meta = $('cam-meta');
  private dot = $('cam-dot');
  private toggle = $('cam-toggle') as HTMLButtonElement;
  private streaming = false;
  private collapsed = false;
  private poll: number | undefined;
  private retry: number | undefined;
  private startedAt = 0;
  private boxes = $('cam-boxes') as HTMLCanvasElement;
  private dets = $('cam-dets');
  private yoloBtn = $('cam-yolo') as HTMLButtonElement;
  private yolo: YoloResult | null = null;
  private yoloAt = 0;
  private yoloWanted = false;
  private yoloStatus = '';
  private target: { box: number[]; w: number; h: number; label: string; at: number } | null = null;

  /** กรอบเป้าหมายของ behavior_node (เดินตาม/ตามหา) — วาดแม้ไม่ได้เปิดปุ่ม YOLO */
  setTarget(box: number[] | null, w: number, h: number, label: string) {
    this.target = box ? { box, w, h, label, at: performance.now() } : null;
  }
  /** ส่งคำสั่งเปิด/ปิด YOLO ไปที่ web_server (ตั้งจาก main.ts) */
  onYoloChange: (on: boolean) => void = () => undefined;

  constructor(private enabled: boolean) {
    try { this.collapsed = localStorage.getItem('luna.cam.collapsed') === '1'; } catch { /* ignore */ }
    this.toggle.addEventListener('click', (e) => { e.stopPropagation(); this.setCollapsed(!this.collapsed); });
    $('cam-view').addEventListener('click', () => this.card.classList.toggle('big'));
    this.img.addEventListener('error', () => this.scheduleRetry());
    document.addEventListener('visibilitychange', () => this.sync());
    this.img.hidden = true;
    if (!enabled) {
      this.meta.textContent = 'โหมดสาธิต';
      this.empty.textContent = 'โหมดสาธิต: ไม่มีภาพจากกล้อง';
    }
    try { this.yoloWanted = localStorage.getItem('luna.cam.yolo') === '1'; } catch { /* ignore */ }
    this.yoloBtn.addEventListener('click', (e) => { e.stopPropagation(); this.toggleYolo(); });
    this.yoloBtn.hidden = !enabled;
    this.setCollapsed(this.collapsed);
    const draw = () => { this.drawBoxes(); requestAnimationFrame(draw); };
    requestAnimationFrame(draw);
  }

  // ---------------- YOLO ----------------
  toggleYolo() {
    this.yoloWanted = !this.yoloWanted;
    try { localStorage.setItem('luna.cam.yolo', this.yoloWanted ? '1' : '0'); } catch { /* ignore */ }
    this.syncYolo();
  }

  /** เปิด YOLO จริงเฉพาะตอนกล้องสตรีมอยู่ (ซ่อนกล้อง/สลับแท็บ = หยุดประมวลผลบน PC) */
  syncYolo() {
    const on = this.yoloWanted && this.streaming;
    this.yoloBtn.classList.toggle('on', this.yoloWanted);
    this.onYoloChange(on);
    if (!on) { this.yolo = null; this.dets.hidden = true; }
    else { this.dets.hidden = false; this.dets.innerHTML = `<span class="meta">YOLO กำลังเริ่ม… ${this.yoloStatus}</span>`; }
  }

  setYoloStatus(st: { state: string; fps?: number; ms?: number }) {
    this.yoloStatus = st.state === 'error' ? '(โหลดโมเดลไม่ได้ ดู log ของ yolo_node)' : st.state === 'loading' ? '(กำลังโหลดโมเดล)' : '';
    if (this.yoloWanted && !this.yolo) this.dets.innerHTML = `<span class="meta">YOLO ${this.yoloStatus || 'รอผล…'}</span>`;
  }

  setYolo(r: YoloResult) {
    if (!this.yoloWanted) return;
    this.yolo = r;
    this.yoloAt = performance.now();
    const count = new Map<string, number>();
    for (const d of r.dets) count.set(d.th, (count.get(d.th) ?? 0) + 1);
    const tags = [...count.entries()].sort((a, b) => b[1] - a[1])
      .map(([th, n]) => {
        const same = r.dets.filter((d) => d.th === th);
        const near = same.filter((d) => d.dist != null).sort((a, b) => a.dist! - b.dist!)[0];
        return `<span class="tag" style="color:${this.color(same[0].cls)}">${th}${n > 1 ? ' ×' + n : ''}` +
          `${near ? ` · ${fmtDist(near)}` : ''}</span>`;
      });
    this.dets.hidden = false;
    this.dets.innerHTML = (tags.length ? tags.join('') : '<span class="meta">ไม่พบวัตถุ</span>') +
      ` <span class="meta">· ${r.ms.toFixed(0)} ms/ภาพ</span>`;
  }

  /** สรุปสิ่งที่เห็น (สำหรับใช้ที่อื่น เช่น ให้หุ่นพูด) */
  get seen(): YoloDet[] { return this.yolo && performance.now() - this.yoloAt < 2000 ? this.yolo.dets : []; }

  private drawTarget(g: CanvasRenderingContext2D, W: number, H: number) {
    const t = this.target;
    if (!t || !this.streaming || performance.now() - t.at > 1500) return;
    const s = Math.min(W / t.w, H / t.h), ox = (W - t.w * s) / 2, oy = (H - t.h * s) / 2;
    const [x1, y1, x2, y2] = t.box;
    const x = ox + x1 * s, y = oy + y1 * s, w = (x2 - x1) * s, h = (y2 - y1) * s;
    g.save();
    g.strokeStyle = '#5cffc9'; g.lineWidth = 4; g.shadowColor = '#5cffc9'; g.shadowBlur = 12;
    g.setLineDash([10, 6]);
    g.strokeRect(x, y, w, h);
    g.setLineDash([]); g.shadowBlur = 0;
    g.font = '700 13px "Noto Sans Thai", system-ui, sans-serif';
    const tw = g.measureText(t.label).width + 12;
    const ly = Math.min(oy + t.h * s - 22, y + h + 2);
    g.fillStyle = '#5cffc9'; g.fillRect(x, ly, tw, 20);
    g.fillStyle = '#04121a'; g.textBaseline = 'top'; g.fillText(t.label, x + 6, ly + 3);
    g.restore();
  }

  private color(cls: number) { return `hsl(${(cls * 47) % 360} 95% 62%)`; }

  private drawBoxes() {
    const c = this.boxes, view = c.parentElement!;
    const W = view.clientWidth, H = view.clientHeight, dpr = Math.min(window.devicePixelRatio, 2);
    if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) { c.width = Math.round(W * dpr); c.height = Math.round(H * dpr); }
    const g = c.getContext('2d')!;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, H);
    this.drawTarget(g, W, H);
    const r = this.yolo;
    if (!r || !this.yoloWanted || !this.streaming) return;
    const age = performance.now() - this.yoloAt;
    if (age > 1500) return;                          // ผลเก่า -> ไม่วาด (กันกรอบค้าง)
    // ภาพแสดงแบบ object-fit: contain -> หาตำแหน่ง/สเกลของภาพจริงในกรอบ
    const s = Math.min(W / r.w, H / r.h), ox = (W - r.w * s) / 2, oy = (H - r.h * s) / 2;
    g.globalAlpha = age > 800 ? 0.5 : 1;
    g.font = '600 12px "Noto Sans Thai", system-ui, sans-serif';
    g.textBaseline = 'top';
    for (const d of r.dets) {
      const [x1, y1, x2, y2] = d.box;
      const x = ox + x1 * s, y = oy + y1 * s, w = (x2 - x1) * s, h = (y2 - y1) * s;
      const col = this.color(d.cls);
      g.strokeStyle = col; g.lineWidth = 2;
      g.strokeRect(x, y, w, h);
      const label = d.dist != null ? `${d.th} ${fmtDist(d)}` : `${d.th} ${(d.conf * 100).toFixed(0)}%`;
      const tw = g.measureText(label).width + 8;
      const ly = y - 18 < 0 ? y : y - 18;
      g.fillStyle = col; g.fillRect(x, ly, tw, 18);
      g.fillStyle = '#06101f'; g.fillText(label, x + 4, ly + 2);
    }
    g.globalAlpha = 1;
  }

  private setCollapsed(c: boolean) {
    this.collapsed = c;
    this.card.classList.toggle('collapsed', c);
    if (c) this.card.classList.remove('big');
    this.toggle.textContent = c ? 'แสดง' : 'ซ่อน';
    try { localStorage.setItem('luna.cam.collapsed', c ? '1' : '0'); } catch { /* ignore */ }
    this.sync();
  }

  /** เปิดสตรีมเฉพาะตอนการ์ดเปิดอยู่และแท็บมองเห็นได้ (ปิดแล้ว server หยุดรับภาพจาก ROS) */
  private sync() {
    const want = this.enabled && !this.collapsed && document.visibilityState === 'visible';
    if (want && !this.streaming) this.start();
    else if (!want && this.streaming) this.stop();
  }

  private start() {
    this.streaming = true;
    this.startedAt = performance.now();
    this.img.hidden = false;
    this.img.src = `/camera.mjpg?t=${Date.now()}`;
    window.clearInterval(this.poll);
    this.poll = window.setInterval(() => void this.refresh(), 1000);
    void this.refresh();
    this.syncYolo();
  }

  private stop() {
    this.streaming = false;
    window.clearInterval(this.poll);
    window.clearTimeout(this.retry);
    this.img.removeAttribute('src');   // ปิดการเชื่อมต่อ MJPEG
    this.img.hidden = true;            // ไม่ให้เบราว์เซอร์แสดงไอคอนภาพเสีย
    this.dot.classList.remove('on');
    this.syncYolo();
  }

  private scheduleRetry() {
    if (!this.streaming) return;
    window.clearTimeout(this.retry);
    this.retry = window.setTimeout(() => { if (this.streaming) this.img.src = `/camera.mjpg?t=${Date.now()}`; }, 2000);
  }

  private async refresh() {
    let st: CamStatus | null = null;
    try {
      const r = await fetch('/camera/status', { cache: 'no-store' });
      if (r.ok) st = await r.json();
    } catch { /* server ไม่ตอบ */ }
    if (!this.streaming) return;
    const live = !!st?.live;
    this.dot.classList.toggle('on', live);
    this.empty.hidden = live;
    if (!st) {
      this.meta.textContent = 'ติดต่อ server ไม่ได้';
      this.empty.textContent = 'ติดต่อ web_server ไม่ได้';
      return;
    }
    const w = this.img.naturalWidth, h = this.img.naturalHeight;
    this.meta.textContent = live
      ? `${st.topic.replace(/\/compressed$/, '')} · ${st.fps.toFixed(0)} fps${w ? ` · ${w}×${h}` : ''}`
      : st.topic.replace(/\/compressed$/, '');
    if (!live && performance.now() - this.startedAt > 3000) {
      this.empty.innerHTML = st.format && !/jpe?g/.test(st.format)
        ? `ภาพจาก ${st.topic} เป็น ${st.format} (ต้องเป็น JPEG)`
        : `ไม่มีภาพจาก <code>${st.topic}</code><br>เปิดกล้องด้วย <code>start_camera:=true</code><br>หรือรัน v4l2_camera เอง`;
    }
  }
}
