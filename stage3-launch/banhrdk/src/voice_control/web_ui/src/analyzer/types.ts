// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// ชนิดข้อมูลกลางของ Data Analyzer — ใช้ร่วมกันทั้งแหล่งข้อมูลแบบ bag และแบบเรียลไทม์

export type TopicKind = 'numeric' | 'events' | 'image' | 'scan' | 'map' | 'path';

export interface TopicInfo {
  name: string;
  type: string;
  count: number;
  hz: number;
}

export interface FieldInfo {
  path: string;
  n: number;
  min: number | null;
  max: number | null;
  mean: number | null;
  const?: boolean;
}

export interface TopicFields {
  topic: string;
  type: string;
  kind: TopicKind;
  count: number;
  fields: FieldInfo[];
  events: number;
}

export interface SeriesData {
  topic: string;
  n_total: number;
  t: number[];
  fields: Record<string, (number | null)[]>;
}

export interface EventItem { t: number; text: string; level?: string; name?: string; topic?: string }

export interface ScanData {
  t: number; frame?: string; angle_min: number; angle_increment: number;
  range_min: number; range_max: number; ranges: (number | null)[];
}

export interface MapData {
  t: number; width: number; height: number; resolution: number;
  origin: [number, number, number]; png: string; frame?: string;
}

export interface MsgData { t: number; type: string; msg: unknown }

/** สัญญาณหนึ่งเส้น = topic + path ของฟิลด์ */
export interface Signal { topic: string; field: string }

export const sigKey = (s: Signal) => `${s.topic}::${s.field}`;

/** แหล่งข้อมูล: ไฟล์ bag (มี duration คงที่) หรือเรียลไทม์ (เวลาเดินไปเรื่อยๆ) */
export interface DataSource {
  readonly kind: 'bag' | 'live';
  readonly label: string;
  /** ช่วงเวลาที่มีข้อมูล (วินาที นับจากเริ่ม) */
  range(): [number, number];
  /** เวลาเริ่ม (unix วินาที) สำหรับแสดงเวลาจริง */
  startUnix(): number;
  topics(): TopicInfo[];
  fields(topic: string): Promise<TopicFields>;
  series(specs: [string, string[]][], t0: number | null, t1: number | null, n: number): Promise<SeriesData[]>;
  events(topic: string): Promise<EventItem[]>;
  message(topic: string, t: number): Promise<MsgData | null>;
  scan(topic: string, t: number): Promise<ScanData | null>;
  imageUrl(topic: string, t: number): string | null;
  map(topic: string, t: number): Promise<MapData | null>;
  path(topic: string, t: number): Promise<{ t: number; xy: [number, number][] } | null>;
  /** แจ้งว่าแผงต้องการ topic นี้ (เรียลไทม์: subscribe) */
  want?(topics: string[]): void;
  dispose(): void;
}

export function kindOfType(type: string): TopicKind {
  if (type === 'std_msgs/msg/String' || type === 'rcl_interfaces/msg/Log') return 'events';
  if (type === 'sensor_msgs/msg/CompressedImage' || type === 'sensor_msgs/msg/Image') return 'image';
  if (type === 'sensor_msgs/msg/LaserScan') return 'scan';
  if (type === 'nav_msgs/msg/OccupancyGrid') return 'map';
  if (type === 'nav_msgs/msg/Path') return 'path';
  return 'numeric';
}

export const KIND_ICON: Record<TopicKind, string> = {
  numeric: '📈', events: '💬', image: '📷', scan: '📡', map: '🗺', path: '〰',
};

export function fmtTime(t: number, withMs = true): string {
  if (!Number.isFinite(t)) return '--:--';
  const neg = t < 0; t = Math.abs(t);
  const m = Math.floor(t / 60), s = t - m * 60;
  const ss = withMs ? s.toFixed(2).padStart(5, '0') : Math.floor(s).toString().padStart(2, '0');
  return `${neg ? '-' : ''}${m}:${ss}`;
}

export function esc(s: string): string {
  return s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]!));
}

/** สีของเส้นที่ n (เข้ากับธีมกรมท่า) */
export const PALETTE = ['#2ee6c8', '#ffb347', '#b28cff', '#ff6b81', '#5cc8ff', '#c6f35c', '#ff8a3d', '#f5f5f5',
  '#7dffb2', '#ffd36e', '#8ea7ff', '#ff9ad5'];
