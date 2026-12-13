// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// แหล่งข้อมูลจากไฟล์ rosbag2 ผ่าน /api/data/* ของ web_server
import type {
  DataSource, EventItem, MapData, MsgData, ScanData, SeriesData, TopicFields, TopicInfo,
} from './types';

export interface BagListItem {
  id: string; name: string; rel: string; root: string; writable: boolean; mtime: number; size_mb: number;
  start?: number; duration?: number; messages?: number; topics?: number; error?: string;
}

export interface BagMeta {
  id: string; name: string; path: string; root: string; writable: boolean;
  start: number; duration: number; messages: number; storage: string; size_mb: number; topics: TopicInfo[];
}

export interface RecordStatus {
  active: boolean; recording?: boolean; name?: string; path?: string; t_start?: number; elapsed?: number; size_mb?: number;
  topics?: string[] | 'all'; exit?: number; stderr_tail?: string;
}

async function j<T>(r: Response): Promise<T> {
  const d = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
  if (!r.ok || (d && (d as { error?: string }).error)) throw new Error((d as { error?: string }).error ?? `HTTP ${r.status}`);
  return d as T;
}

export const api = {
  bags: () => fetch('/api/data/bags', { cache: 'no-store' }).then((r) => j<{ bags: BagListItem[]; record: RecordStatus }>(r)),
  bag: (id: string) => fetch(`/api/data/bag?id=${id}`).then((r) => j<BagMeta>(r)),
  record: () => fetch('/api/data/record', { cache: 'no-store' }).then((r) => j<RecordStatus>(r)),
  recordStart: (b: { name: string; topics: string[]; exclude_images: boolean; max_duration: number }) =>
    fetch('/api/data/record/start', { method: 'POST', body: JSON.stringify(b) }).then((r) => j<RecordStatus>(r)),
  recordStop: () => fetch('/api/data/record/stop', { method: 'POST' }).then((r) => j<RecordStatus>(r)),
  remove: (id: string) => fetch('/api/data/delete', { method: 'POST', body: JSON.stringify({ id }) }).then((r) => j<{ ok: boolean }>(r)),
  async export(b: { id: string; specs: [string, string[]][]; fmt: string; t0: number | null; t1: number | null; merged: boolean; rate: number | null }) {
    const r = await fetch('/api/data/export', { method: 'POST', body: JSON.stringify(b) });
    if (!r.ok) throw new Error((await r.json().catch(() => ({ error: r.statusText }))).error);
    const cd = r.headers.get('Content-Disposition') ?? '';
    const m = /filename\*=UTF-8''([^;]+)/.exec(cd);
    return { blob: await r.blob(), name: m ? decodeURIComponent(m[1]) : `export.${b.fmt}` };
  },
};

export class BagSource implements DataSource {
  readonly kind = 'bag' as const;
  readonly label: string;
  private fieldCache = new Map<string, Promise<TopicFields>>();
  private eventCache = new Map<string, Promise<EventItem[]>>();

  constructor(readonly meta: BagMeta) {
    this.label = meta.name;
  }

  range(): [number, number] { return [0, this.meta.duration]; }
  startUnix() { return this.meta.start; }
  topics() { return this.meta.topics; }

  fields(topic: string) {
    let p = this.fieldCache.get(topic);
    if (!p) {
      p = fetch(`/api/data/fields?id=${this.meta.id}&topic=${encodeURIComponent(topic)}`).then((r) => j<TopicFields>(r));
      p.catch(() => this.fieldCache.delete(topic));
      this.fieldCache.set(topic, p);
    }
    return p;
  }

  async series(specs: [string, string[]][], t0: number | null, t1: number | null, n: number) {
    if (!specs.length) return [];
    const r = await fetch('/api/data/series', {
      method: 'POST', body: JSON.stringify({ id: this.meta.id, specs, t0, t1, n }),
    });
    return (await j<{ series: SeriesData[] }>(r)).series;
  }

  events(topic: string) {
    let p = this.eventCache.get(topic);
    if (!p) {
      p = fetch(`/api/data/events?id=${this.meta.id}&topic=${encodeURIComponent(topic)}`)
        .then((r) => j<{ events: EventItem[] }>(r)).then((d) => d.events.map((e) => ({ ...e, topic })));
      this.eventCache.set(topic, p);
    }
    return p;
  }

  private q(topic: string, t: number) { return `id=${this.meta.id}&topic=${encodeURIComponent(topic)}&t=${t.toFixed(3)}`; }

  message(topic: string, t: number) { return fetch(`/api/data/msg?${this.q(topic, t)}`).then((r) => j<MsgData | null>(r)); }
  scan(topic: string, t: number) { return fetch(`/api/data/scan?${this.q(topic, t)}`).then((r) => j<ScanData | null>(r)); }
  map(topic: string, t: number) { return fetch(`/api/data/map?${this.q(topic, t)}`).then((r) => j<MapData | null>(r)); }
  path(topic: string, t: number) {
    return fetch(`/api/data/path?${this.q(topic, t)}`).then((r) => j<{ t: number; xy: [number, number][] } | null>(r));
  }
  imageUrl(topic: string, t: number) {
    // ปัดเวลาให้ cache ของเบราว์เซอร์ใช้ซ้ำได้ตอนเล่นวน
    return `/api/data/image?${this.q(topic, Math.round(t * 20) / 20)}`;
  }

  dispose() { /* ไม่มีอะไรค้าง */ }
}
