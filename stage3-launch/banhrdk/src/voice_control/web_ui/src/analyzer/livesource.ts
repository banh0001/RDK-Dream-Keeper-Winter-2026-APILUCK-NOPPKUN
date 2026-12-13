// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// แหล่งข้อมูลเรียลไทม์: subscribe ผ่าน rosbridge (wss://<host>/rosbridge) แล้วเก็บเป็น ring buffer ในเบราว์เซอร์
// กติกาการแตกฟิลด์เหมือน bag_analyzer.flatten (ชื่อฟิลด์ตรงกันทั้งสองโหมด)
import ROSLIB from 'roslib';
import {
  kindOfType, type DataSource, type EventItem, type MapData, type MsgData, type ScanData, type SeriesData,
  type TopicFields, type TopicInfo,
} from './types';

const ARRAY_EXPAND = 16;
const MSG_SEQ_EXPAND = 12;
const LOG_LEVEL: Record<number, string> = { 10: 'DEBUG', 20: 'INFO', 30: 'WARN', 40: 'ERROR', 50: 'FATAL' };

export function flattenJson(o: any, prefix = '', out: Record<string, number> = {}): Record<string, number> {
  if (o === null || typeof o !== 'object') return out;
  const keys = Object.keys(o);
  if (keys.length === 4 && ['x', 'y', 'z', 'w'].every((k) => typeof o[k] === 'number') && /orientation|rotation|quat/i.test(prefix)) {
    const { x, y, z, w } = o;
    out[prefix + 'x'] = x; out[prefix + 'y'] = y; out[prefix + 'z'] = z; out[prefix + 'w'] = w;
    const d = 180 / Math.PI;
    out[prefix + 'roll_deg'] = Math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y)) * d;
    out[prefix + 'pitch_deg'] = Math.asin(Math.max(-1, Math.min(1, 2 * (w * y - z * x)))) * d;
    out[prefix + 'yaw_deg'] = Math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)) * d;
    return out;
  }
  if (keys.length === 2 && 'sec' in o && 'nanosec' in o) {
    out[prefix.replace(/\.$/, '')] = o.sec + o.nanosec * 1e-9;
    return out;
  }
  const labels: string[] | null = Array.isArray(o.name) && typeof o.name[0] === 'string' ? o.name : null;
  for (const k of keys) {
    const v = o[k];
    const path = prefix + k;
    if (typeof v === 'number') out[path] = v;
    else if (typeof v === 'boolean') out[path] = v ? 1 : 0;
    else if (Array.isArray(v)) {
      if (v.length && typeof v[0] === 'number') {
        if (labels && labels.length === v.length) v.forEach((x: number, i: number) => { out[`${path}[${labels[i]}]`] = x; });
        else if (v.length <= ARRAY_EXPAND) v.forEach((x: number, i: number) => { out[`${path}[${i}]`] = x; });
        else {
          let mn = Infinity, mx = -Infinity, sum = 0, n = 0;
          for (const x of v) if (typeof x === 'number' && Number.isFinite(x)) { n++; sum += x; if (x < mn) mn = x; if (x > mx) mx = x; }
          out[`${path}.len`] = v.length; out[`${path}.valid`] = n;
          if (n) { out[`${path}.min`] = mn; out[`${path}.max`] = mx; out[`${path}.mean`] = sum / n; }
        }
      } else if (v.length && typeof v[0] === 'object') {
        out[`${path}.len`] = v.length;
        v.forEach((el: any, i: number) => {
          let key: string | null = el?.child_frame_id || (typeof el?.name === 'string' && el.name) || null;
          if (key === null) { if (i >= MSG_SEQ_EXPAND) return; key = String(i); }
          flattenJson(el, `${path}[${key}].`, out);
        });
      } else if (!v.length && /transforms|status|poses|detections/.test(k)) out[`${path}.len`] = 0;
    } else if (v && typeof v === 'object') flattenJson(v, path + '.', out);
  }
  return out;
}

interface Buf {
  topic: string; type: string;
  sub: ROSLIB.Topic | null;
  t: number[];
  cols: Map<string, number[]>;
  msgs: { t: number; m: any }[];     // ข้อความเต็มล่าสุด (สำหรับ message/scan/map)
  events: EventItem[];
  count: number;
  stamps: number[];                  // สำหรับคำนวณ Hz
  firstMsg: Promise<void>;
  resolveFirst: () => void;
}

export interface LiveOptions { retention: number; maxSamples: number; cameraTopic: string }

export class LiveSource implements DataSource {
  readonly kind = 'live' as const;
  readonly label = 'เรียลไทม์ (LIVE)';
  private ros: ROSLIB.Ros;
  private t0 = Date.now() / 1000;
  private topicList: TopicInfo[] = [];
  private bufs = new Map<string, Buf>();
  private wanted = new Set<string>();
  private pinned = new Set<string>();     // topic ที่เปิดดูฟิลด์ใน sidebar
  private timer: number;
  paused = false;
  connected = false;
  onTopics: () => void = () => undefined;
  onStatus: (ok: boolean) => void = () => undefined;

  constructor(private opt: LiveOptions = { retention: 600, maxSamples: 60000, cameraTopic: '/image_raw' }) {
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    this.ros = new ROSLIB.Ros({ url: `${proto}//${location.host}/rosbridge` });
    this.ros.on('connection', () => { this.connected = true; this.onStatus(true); this.refreshTopics(); this.resubscribe(); });
    this.ros.on('close', () => { this.connected = false; this.onStatus(false); this.bufs.forEach((b) => { b.sub = null; }); });
    this.ros.on('error', () => { this.connected = false; this.onStatus(false); });
    this.timer = window.setInterval(() => { this.refreshTopics(); this.trim(); }, 3000);
  }

  now() { return Date.now() / 1000 - this.t0; }
  range(): [number, number] { const n = this.now(); return [Math.max(0, n - this.opt.retention), n]; }
  startUnix() { return this.t0; }
  setRetention(sec: number) { this.opt.retention = sec; }

  topics(): TopicInfo[] {
    return this.topicList.map((t) => {
      const b = this.bufs.get(t.name);
      return b ? { ...t, count: b.count, hz: this.hz(b) } : t;
    });
  }

  private hz(b: Buf) {
    const now = performance.now();
    while (b.stamps.length && now - b.stamps[0] > 5000) b.stamps.shift();
    return b.stamps.length > 1 ? Math.round(((b.stamps.length - 1) / ((now - b.stamps[0]) / 1000)) * 10) / 10 : 0;
  }

  private refreshTopics() {
    if (!this.connected) return;
    new ROSLIB.Service({ ros: this.ros, name: '/rosapi/topics', serviceType: 'rosapi_msgs/srv/Topics' })
      .callService({}, (res: { topics: string[]; types: string[] }) => {
        const list = res.topics.map((name, i) => ({ name, type: res.types[i], count: 0, hz: 0 }))
          .filter((t) => !t.name.startsWith('/rosapi') && t.name !== '/client_count' && t.name !== '/connected_clients')
          .sort((a, b) => a.name.localeCompare(b.name));
        const changed = list.length !== this.topicList.length || list.some((t, i) => t.name !== this.topicList[i]?.name);
        this.topicList = list;
        if (changed) this.onTopics();
      }, () => undefined);
  }

  private typeOf(topic: string) { return this.topicList.find((t) => t.name === topic)?.type ?? ''; }

  private ensure(topic: string): Buf {
    let b = this.bufs.get(topic);
    if (!b) {
      let resolveFirst = () => undefined as void;
      const firstMsg = new Promise<void>((r) => { resolveFirst = r; });
      b = { topic, type: this.typeOf(topic), sub: null, t: [], cols: new Map(), msgs: [], events: [], count: 0, stamps: [],
        firstMsg, resolveFirst };
      this.bufs.set(topic, b);
    }
    if (!b.sub && this.connected) this.subscribe(b);
    return b;
  }

  private subscribe(b: Buf) {
    if (!b.type) b.type = this.typeOf(b.topic);
    if (!b.type) return;
    const kind = kindOfType(b.type);
    if (kind === 'image') return;              // ภาพสดใช้ /camera.mjpg ของ web_server (ไม่ส่งผ่าน rosbridge)
    const throttle = kind === 'scan' ? 100 : kind === 'map' ? 1000 : kind === 'numeric' ? 20 : 0;
    b.sub = new ROSLIB.Topic({ ros: this.ros, name: b.topic, messageType: b.type, throttle_rate: throttle, queue_length: 1 });
    b.sub.subscribe((m: any) => this.onMsg(b, m, kind));
  }

  private onMsg(b: Buf, m: any, kind: string) {
    if (this.paused) return;
    const t = this.now();
    b.count++;
    b.stamps.push(performance.now());
    if (b.type === 'std_msgs/msg/String') b.events.push({ t, text: m.data, topic: b.topic });
    else if (b.type === 'rcl_interfaces/msg/Log') b.events.push({ t, text: m.msg, level: LOG_LEVEL[m.level] ?? String(m.level), name: m.name, topic: b.topic });
    const flat: Record<string, number> = kind === 'map' ? { 'info.width': m.info.width, 'info.height': m.info.height, 'info.resolution': m.info.resolution } : flattenJson(m);
    const n = b.t.length;
    for (const k of Object.keys(flat)) if (!b.cols.has(k)) b.cols.set(k, new Array(n).fill(NaN));
    for (const [k, col] of b.cols) col.push(k in flat ? flat[k] : NaN);
    b.t.push(t);
    b.msgs.push({ t, m });
    if (b.msgs.length > (kind === 'map' ? 3 : 120)) b.msgs.shift();
    if (b.count === 1) b.resolveFirst();
  }

  private trim() {
    const tmin = this.now() - this.opt.retention;
    for (const b of this.bufs.values()) {
      let cut = 0;
      while (cut < b.t.length && b.t[cut] < tmin) cut++;
      cut = Math.max(cut, b.t.length - this.opt.maxSamples);
      if (cut > 0) { b.t.splice(0, cut); for (const c of b.cols.values()) c.splice(0, cut); }
      while (b.events.length && b.events[0].t < tmin) b.events.shift();
    }
  }

  /** topic ที่แผงต้องใช้: subscribe ที่ยังไม่ได้, ยกเลิกที่ไม่ใช้แล้ว (ยกเว้นที่ปักไว้ใน sidebar) */
  want(topics: string[]) {
    this.wanted = new Set(topics);
    for (const t of topics) this.ensure(t);
    for (const [name, b] of this.bufs) {
      if (!this.wanted.has(name) && !this.pinned.has(name) && b.sub) { b.sub.unsubscribe(); b.sub = null; }
    }
  }
  pin(topic: string, on: boolean) { if (on) { this.pinned.add(topic); this.ensure(topic); } else this.pinned.delete(topic); }

  private resubscribe() {
    for (const name of new Set([...this.wanted, ...this.pinned])) this.ensure(name);
  }

  async fields(topic: string): Promise<TopicFields> {
    const b = this.ensure(topic);
    await Promise.race([b.firstMsg, new Promise((r) => setTimeout(r, 3000))]);
    const fields = [...b.cols.entries()].map(([path, a]) => {
      let mn = Infinity, mx = -Infinity, s = 0, n = 0;
      for (const x of a) if (Number.isFinite(x)) { n++; s += x; if (x < mn) mn = x; if (x > mx) mx = x; }
      return { path, n, min: n ? mn : null, max: n ? mx : null, mean: n ? s / n : null, const: n > 0 && mn === mx };
    }).sort((a, c) => a.path.localeCompare(c.path));
    return { topic, type: b.type || this.typeOf(topic), kind: kindOfType(b.type || this.typeOf(topic)), count: b.count, fields, events: b.events.length };
  }

  async series(specs: [string, string[]][], t0: number | null, t1: number | null, n: number): Promise<SeriesData[]> {
    return specs.map(([topic, paths]) => {
      const b = this.ensure(topic);
      let i0 = 0, i1 = b.t.length;
      if (t0 !== null) while (i0 < i1 && b.t[i0] < t0) i0++;
      if (t1 !== null) while (i1 > i0 && b.t[i1 - 1] > t1) i1--;
      const idx = decimateIdx(b.t, paths.map((p) => b.cols.get(p) ?? []), i0, i1, n);
      const fields: Record<string, (number | null)[]> = {};
      for (const p of paths) {
        const c = b.cols.get(p);
        fields[p] = idx.map((i) => { const v = c?.[i]; return v === undefined || !Number.isFinite(v) ? null : v; });
      }
      return { topic, n_total: i1 - i0, t: idx.map((i) => b.t[i]), fields };
    });
  }

  async events(topic: string) { return this.ensure(topic).events.slice(); }

  private msgAt(topic: string, t: number) {
    const b = this.ensure(topic);
    let best: { t: number; m: any } | null = null;
    for (const x of b.msgs) { if (x.t <= t + 1e-3) best = x; else break; }
    return best ?? b.msgs[0] ?? null;
  }

  async message(topic: string, t: number): Promise<MsgData | null> {
    const x = this.msgAt(topic, t);
    return x ? { t: x.t, type: this.typeOf(topic), msg: shorten(x.m) } : null;
  }

  async scan(topic: string, t: number): Promise<ScanData | null> {
    const x = this.msgAt(topic, t);
    if (!x) return null;
    const m = x.m;
    return { t: x.t, frame: m.header?.frame_id, angle_min: m.angle_min, angle_increment: m.angle_increment,
      range_min: m.range_min, range_max: m.range_max, ranges: m.ranges };
  }

  imageUrl(topic: string): string | null {
    const cam = this.opt.cameraTopic.replace(/\/$/, '');
    if (topic === cam || topic === `${cam}/compressed`) return `/camera.jpg?ts=${Date.now()}`;
    return null;
  }

  async map(topic: string, t: number): Promise<MapData | null> {
    const x = this.msgAt(topic, t);
    if (!x) return null;
    const m = x.m, w = m.info.width, h = m.info.height;
    const c = document.createElement('canvas');
    c.width = w; c.height = h;
    const g = c.getContext('2d')!;
    const img = g.createImageData(w, h);
    for (let y = 0; y < h; y++) {
      for (let xx = 0; xx < w; xx++) {
        const v = m.data[y * w + xx];
        const g8 = v < 0 ? 128 : 255 - Math.min(100, v) * 2.55;
        const o = ((h - 1 - y) * w + xx) * 4;
        img.data[o] = img.data[o + 1] = img.data[o + 2] = g8; img.data[o + 3] = 255;
      }
    }
    g.putImageData(img, 0, 0);
    const q = m.info.origin.orientation;
    return { t: x.t, width: w, height: h, resolution: m.info.resolution,
      origin: [m.info.origin.position.x, m.info.origin.position.y, Math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))],
      png: c.toDataURL('image/png').split(',')[1], frame: m.header?.frame_id };
  }

  async path(topic: string, t: number) {
    const x = this.msgAt(topic, t);
    return x ? { t: x.t, xy: (x.m.poses ?? []).map((p: any) => [p.pose.position.x, p.pose.position.y] as [number, number]) } : null;
  }

  /** ข้อมูลทั้งหมดใน buffer สำหรับ export (CSV/JSON ฝั่งเบราว์เซอร์) */
  dump(topic: string, paths: string[], t0: number | null, t1: number | null) {
    const b = this.ensure(topic);
    const rows: number[][] = [];
    for (let i = 0; i < b.t.length; i++) {
      if ((t0 !== null && b.t[i] < t0) || (t1 !== null && b.t[i] > t1)) continue;
      rows.push([b.t[i], ...paths.map((p) => b.cols.get(p)?.[i] ?? NaN)]);
    }
    return { rows, events: b.events.filter((e) => (t0 === null || e.t >= t0) && (t1 === null || e.t <= t1)) };
  }

  allFields(topic: string) { return [...(this.bufs.get(topic)?.cols.keys() ?? [])]; }

  clear() {
    for (const b of this.bufs.values()) { b.t = []; b.cols = new Map(); b.msgs = []; b.events = []; }
    this.t0 = Date.now() / 1000;
  }

  dispose() {
    window.clearInterval(this.timer);
    for (const b of this.bufs.values()) b.sub?.unsubscribe();
    this.ros.close();
  }
}

/** index ของจุดที่จะส่งให้กราฟ: ไม่เกิน n จุด เก็บ min/max ของแต่ละช่อง */
function decimateIdx(t: number[], cols: number[][], i0: number, i1: number, n: number): number[] {
  const len = i1 - i0;
  if (len <= n) return Array.from({ length: len }, (_, k) => i0 + k);
  const buckets = Math.max(1, Math.floor(n / 2));
  const out: number[] = [];
  for (let b = 0; b < buckets; b++) {
    const a = i0 + Math.floor((b * len) / buckets), e = i0 + Math.floor(((b + 1) * len) / buckets);
    if (e <= a) continue;
    const pick = new Set<number>([a, e - 1]);
    for (const c of cols) {
      let mi = -1, ma = -1;
      for (let i = a; i < e; i++) {
        const v = c[i];
        if (!Number.isFinite(v)) continue;
        if (mi < 0 || v < c[mi]) mi = i;
        if (ma < 0 || v > c[ma]) ma = i;
      }
      if (mi >= 0) { pick.add(mi); pick.add(ma); }
    }
    out.push(...[...pick].sort((x, y) => x - y));
  }
  void t;
  return out;
}

/** ย่อ array ยาวในข้อความ (เหมือน _clean ฝั่ง Python) */
function shorten(o: any, max = 64): any {
  if (Array.isArray(o)) return o.length > max ? { __len__: o.length, head: o.slice(0, max).map((x) => shorten(x, max)) } : o.map((x) => shorten(x, max));
  if (typeof o === 'string' && o.length > 400) return `${o.slice(0, 80)}… <${o.length} ตัวอักษร>`;
  if (o && typeof o === 'object') { const r: any = {}; for (const k of Object.keys(o)) r[k] = shorten(o[k], max); return r; }
  return o;
}
