// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// Data Analyzer (แบบ MATLAB ROS Data Analyzer): เปิด bag / ดูเรียลไทม์, หลายแผง, แถบเวลา, export, อัด bag
import '@fontsource/noto-sans-thai/400.css';
import '@fontsource/noto-sans-thai/600.css';
import 'uplot/dist/uPlot.min.css';
import './an.css';

import { BagSource, api, type BagListItem, type RecordStatus } from './bagsource';
import { LiveSource } from './livesource';
import {
  PANEL_TITLE, createPanel, download, fmtNum, type Ctx, type Panel, type PanelConfig, type PanelType, PlotPanel,
} from './panels';
import {
  KIND_ICON, PALETTE, esc, fmtTime, kindOfType, sigKey, type DataSource, type EventItem, type Signal, type TopicFields,
} from './types';

const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;

// ============================================================================ state
let src: DataSource | null = null;
let srcKey = '';
let bags: BagListItem[] = [];
let panels: Panel[] = [];
let active: Panel | null = null;
let t = 0;
let playing = false;
let speed = 1;
let view: [number, number] | null = null;
let sel: [number, number] | null = null;
let liveFollow = true;
const colors = new Map<string, string>();
const fieldCache = new Map<string, TopicFields>();
const expanded = new Set<string>();
const checked = new Set<string>();
let timelineEvents: EventItem[] = [];

const isLive = () => src?.kind === 'live';

// ============================================================================ ctx ที่ส่งให้แผง
const ctx: Ctx = {
  src: () => src!,
  time: () => t,
  seek: (v) => seek(v),
  view: () => view,
  setView: (v) => setView(v),
  selection: () => sel,
  live: () => isLive(),
  plotSignals: () => panels.flatMap((p) => (p instanceof PlotPanel ? p.signals : [])),
  colorOf: (s) => colorOf(s),
  activate: (p) => setActive(p),
  changed: () => { saveLayout(); syncWants(); },
  remove: (p) => removePanel(p),
  toast: (m, bad) => toast(m, bad),
  exportPanelData: (p) => { if (p instanceof PlotPanel) void exportSignals(p.signals, 'csv'); },
};

function colorOf(s: Signal) {
  const k = sigKey(s);
  let c = colors.get(k);
  if (!c) { c = PALETTE[colors.size % PALETTE.length]; colors.set(k, c); }
  return c;
}

// ============================================================================ แหล่งข้อมูล
async function loadBags() {
  try {
    const d = await api.bags();
    bags = d.bags;
    renderBags();
    renderRecord(d.record);
  } catch (e) { toast(`โหลดรายการ bag ไม่ได้: ${(e as Error).message}`, true); }
}

function renderBags() {
  const q = $<HTMLInputElement>('bag-filter').value.trim().toLowerCase();
  const groups = new Map<string, BagListItem[]>();
  for (const b of bags) {
    if (q && !b.rel.toLowerCase().includes(q)) continue;
    groups.set(b.root, [...(groups.get(b.root) ?? []), b]);
  }
  $('bag-list').innerHTML = [...groups.entries()].map(([root, list]) => `<div class="bag-group">${esc(root)} <span class="muted">${list.length}</span></div>` +
    list.map((b) => `<div class="bag${src?.kind === 'bag' && (src as BagSource).meta.id === b.id ? ' on' : ''}${b.error ? ' broken' : ''}" data-id="${b.id}" title="${esc(b.rel)}${b.error ? '\n' + esc(b.error) : ''}">
      <div class="bag-name">${esc(b.rel)}</div>
      <div class="bag-meta">${b.duration != null ? fmtTime(b.duration, false) : '—'} · ${b.topics ?? '?'} topic · ${b.size_mb} MB${b.writable ? '' : ' · 🔒'}</div></div>`).join('')).join('')
    || '<p class="hint">ไม่พบไฟล์ bag (อัดได้จากกล่อง ⏺ ด้านล่าง)</p>';
}

async function openBag(id: string) {
  stop();
  toast('กำลังเปิด bag…');
  try {
    const meta = await api.bag(id);
    setSource(new BagSource(meta), `bag:${meta.name}`);
    toast(`เปิด ${meta.name} · ${fmtTime(meta.duration, false)} · ${meta.topics.length} topic`);
  } catch (e) { toast(`เปิด bag ไม่ได้: ${(e as Error).message}`, true); }
}

function openLive() {
  stop();
  const live = new LiveSource();
  let laidOut = false;
  live.onTopics = () => {
    renderTopics();
    // layout เริ่มต้นต้องรู้ว่ามี topic อะไร -> สร้างเมื่อรายการ topic มาถึงครั้งแรก (ถ้าผู้ใช้ยังไม่ได้จัดเอง)
    if (!laidOut && src === live && !loadLayout() && live.topics().length) { laidOut = true; buildPanels(defaultLayout()); }
  };
  live.onStatus = (ok) => { $('src-label').classList.toggle('bad', !ok); if (!ok) toast('rosbridge หลุดการเชื่อมต่อ — รัน voice_control อยู่ไหม', true); };
  setSource(live, 'live');
  live.setRetention(Number($<HTMLSelectElement>('live-win').value) * 3);
  liveFollow = true;
  playing = true;
  updatePlayBtn();
}

function setSource(s: DataSource, key: string) {
  src?.dispose();
  src = s; srcKey = key;
  fieldCache.clear(); expanded.clear(); checked.clear(); colors.clear();
  t = 0; view = null; sel = null;
  document.body.classList.toggle('is-live', isLive());
  $('live-btn').classList.toggle('on', isLive());
  $('live-win').hidden = !isLive();
  $('src-label').textContent = s.label;
  $('src-label').classList.remove('bad');
  renderBags();
  renderTopics();
  buildPanels(loadLayout() ?? defaultLayout());
  updatePlayBtn();
}

// ============================================================================ รายการ topic / ฟิลด์
function renderTopics() {
  if (!src) { $('topic-list').innerHTML = '<p class="hint">เลือก ● LIVE หรือไฟล์ bag</p>'; return; }
  const q = $<HTMLInputElement>('field-filter').value.trim().toLowerCase();
  const topics = src.topics();
  $('topic-count').textContent = `${topics.length}`;
  $('topic-list').innerHTML = topics.map((tp) => {
    const kind = kindOfType(tp.type);
    const f = fieldCache.get(tp.name);
    const fieldsMatch = q && f ? f.fields.filter((x) => x.path.toLowerCase().includes(q)) : null;
    if (q && !tp.name.toLowerCase().includes(q) && !(fieldsMatch && fieldsMatch.length)) return '';
    const open = expanded.has(tp.name) || !!(fieldsMatch && fieldsMatch.length);
    const quick = kind === 'scan' ? 'scan' : kind === 'image' ? 'image' : kind === 'map' ? 'map' : kind === 'events' ? 'log' : null;
    let inner = '';
    if (open) {
      if (!f) inner = '<div class="fld muted">กำลังโหลดฟิลด์…</div>';
      else {
        const list = (fieldsMatch ?? f.fields);
        inner = list.slice(0, 400).map((x) => `<div class="fld${x.const ? ' const' : ''}" data-topic="${esc(tp.name)}" data-field="${esc(x.path)}" title="คลิก = เพิ่มลงกราฟที่เลือก">
          <span class="fp">${esc(x.path)}</span><span class="fr">${x.min == null ? '' : x.const ? fmtNum(x.min) : `${fmtNum(x.min)} … ${fmtNum(x.max!)}`}</span></div>`).join('')
          + (list.length > 400 ? `<div class="fld muted">… อีก ${list.length - 400} ฟิลด์ (พิมพ์ค้นหา)</div>` : '')
          + (f.events ? `<div class="fld muted">💬 ${f.events} ข้อความ — เปิดในแผง Log</div>` : '')
          + (!list.length && !f.events ? '<div class="fld muted">ไม่มีฟิลด์ตัวเลข</div>' : '');
      }
    }
    return `<div class="tp${open ? ' open' : ''}" data-topic="${esc(tp.name)}">
      <div class="tp-row"><input type="checkbox" class="tp-chk"${checked.has(tp.name) ? ' checked' : ''} title="เลือกสำหรับอัด/export">
        <span class="tp-ic">${KIND_ICON[kind]}</span><span class="tp-name">${esc(tp.name)}</span>
        ${quick ? `<button class="tp-open" data-open="${quick}" title="เปิดในแผงใหม่">${PANEL_TITLE[quick as PanelType].split(' ')[0]}＋</button>` : ''}
        <span class="tp-n">${tp.hz ? `${tp.hz} Hz` : tp.count ? tp.count : ''}</span></div>
      <div class="tp-type">${esc(tp.type.replace('/msg/', '/'))}</div>${inner}</div>`;
  }).join('') || '<p class="hint">ไม่มี topic</p>';
}

async function toggleTopic(name: string) {
  if (expanded.has(name)) { expanded.delete(name); (src as LiveSource).pin?.(name, false); renderTopics(); return; }
  expanded.add(name);
  if (isLive()) (src as LiveSource).pin(name, true);
  renderTopics();
  await loadFields(name);
}

async function loadFields(name: string) {
  if (!src) return;
  try {
    const f = await src.fields(name);
    fieldCache.set(name, f);
  } catch (e) { toast(`${name}: ${(e as Error).message}`, true); }
  renderTopics();
}

function addSignalToActive(s: Signal) {
  let p = active instanceof PlotPanel ? active : panels.find((x) => x instanceof PlotPanel) as PlotPanel | undefined;
  if (!p) p = addPanel({ type: 'plot', signals: [] }) as PlotPanel;
  setActive(p);
  p.addSignal(s);
  syncWants();
}

// ============================================================================ แผง
function buildPanels(cfgs: PanelConfig[]) {
  panels.forEach((p) => p.destroy());
  panels = [];
  $('grid').innerHTML = '';
  for (const c of cfgs) addPanel(c, false);
  setActive(panels[0] ?? null);
  syncWants();
  void reloadAll();
}

function addPanel(cfg: PanelConfig, reload = true): Panel {
  const p = createPanel(ctx, cfg);
  panels.push(p);
  $('grid').append(p.el);
  if (reload) { setActive(p); saveLayout(); syncWants(); void p.reload(); }
  return p;
}

function removePanel(p: Panel) {
  panels = panels.filter((x) => x !== p);
  p.destroy();
  if (active === p) setActive(panels[0] ?? null);
  saveLayout(); syncWants();
}

function setActive(p: Panel | null) {
  if (active === p) return;
  active?.el.classList.remove('active');
  active = p;
  p?.el.classList.add('active');
}

function syncWants() {
  src?.want?.([...new Set(panels.flatMap((p) => p.topics()))]);
  void refreshTimelineEvents();
}

async function reloadAll() {
  await Promise.all(panels.map((p) => Promise.resolve(p.reload()).catch(() => undefined)));
  panels.forEach((p) => p.tick(t));
}

function layoutKey() { return `luna.analyzer.layout.${srcKey}`; }
function saveLayout() {
  try {
    localStorage.setItem(layoutKey(), JSON.stringify(panels.map((p) => p.cfg)));
    localStorage.setItem('luna.analyzer.layout.last', JSON.stringify(panels.map((p) => p.cfg)));
  } catch { /* ignore */ }
}
function loadLayout(): PanelConfig[] | null {
  try {
    const own = localStorage.getItem(layoutKey());
    if (own) return JSON.parse(own);
  } catch { /* ignore */ }
  return null;
}

/** layout เริ่มต้นตาม topic ที่มี (เหมือนที่คนส่วนใหญ่ดูกับหุ่นแมคคานัม) */
function defaultLayout(): PanelConfig[] {
  const names = new Set(src!.topics().map((x) => x.name));
  const has = (n: string) => names.has(n);
  const out: PanelConfig[] = [];
  const odom = ['/odom', '/odometry/filtered', '/odom/unfiltered'].find(has);
  const sig: Signal[] = [];
  if (odom) sig.push({ topic: odom, field: 'twist.twist.linear.x' }, { topic: odom, field: 'twist.twist.angular.z' });
  const cmd = ['/cmd_vel', '/cmd_vel_voice'].find(has);
  if (cmd) sig.push({ topic: cmd, field: 'linear.x' }, { topic: cmd, field: 'angular.z' });
  out.push({ type: 'plot', signals: sig, title: '📈 ความเร็ว: สั่ง vs จริง' });
  if (odom) out.push({ type: 'xy', topic: odom, title: '〰 เส้นทางหุ่น (odom)' });
  if (odom) out.push({ type: 'plot', signals: [{ topic: odom, field: 'pose.pose.orientation.yaw_deg' }], title: '📈 มุมหัน yaw (องศา)' });
  const scan = src!.topics().find((x) => kindOfType(x.type) === 'scan');
  if (scan) out.push({ type: 'scan', topic: scan.name });
  const map = src!.topics().find((x) => kindOfType(x.type) === 'map' && /^\/map$|global/.test(x.name));
  if (map) out.push({ type: 'map', topic: map.name, pose: has('/amcl_pose') ? '/amcl_pose' : undefined, plan: has('/plan') ? '/plan' : undefined });
  const img = src!.topics().find((x) => kindOfType(x.type) === 'image');
  if (img && !isLive()) out.push({ type: 'image', topic: img.name });
  const ev = src!.topics().filter((x) => kindOfType(x.type) === 'events').map((x) => x.name);
  if (ev.length) out.push({ type: 'log', topics: ev.filter((n) => /rosout|voice\/(text|reply)/.test(n)).slice(0, 4) });
  if (out.length < 2) out.push({ type: 'msg', topic: src!.topics()[0]?.name });
  return out;
}

// ============================================================================ เวลา / เล่น
function seek(v: number) {
  if (!src) return;
  const [a, b] = src.range();
  t = Math.max(a, Math.min(b, v));
  if (isLive()) liveFollow = b - t < 0.5;
  panels.forEach((p) => p.tick(t));
  drawTimeline();
}

function setView(v: [number, number] | null) {
  view = v;
  if (isLive()) liveFollow = v === null;
  panels.forEach((p) => { if (p instanceof PlotPanel) void p.reload(); });
  drawTimeline();
}

function play() {
  if (!src) return;
  if (isLive()) {
    // LIVE: ปุ่มนี้ = หยุดรับข้อมูลชั่วคราว (ดูย้อนใน buffer ได้)
    const live = src as LiveSource;
    live.paused = !live.paused;
    playing = !live.paused;
    if (playing) { liveFollow = true; view = null; }
    updatePlayBtn();
    return;
  }
  const [a, b] = src.range();
  if (t >= b - 1e-3) t = sel ? sel[0] : a;
  playing = !playing;
  updatePlayBtn();
}
function stop() { playing = false; updatePlayBtn(); }
function updatePlayBtn() {
  $('play').textContent = isLive() ? (playing ? '⏸' : '▶') : playing ? '⏸' : '▶';
  $('play').title = isLive() ? (playing ? 'หยุดรับข้อมูลชั่วคราว (Space)' : 'รับข้อมูลต่อ (Space)') : 'เล่น/หยุด (Space)';
}

let lastFrame = performance.now();
let liveTick = 0;
function frame(now: number) {
  const dt = Math.min(0.25, (now - lastFrame) / 1000);
  lastFrame = now;
  if (src && !isLive() && playing) {
    const [a, b] = src.range();
    const end = sel ? sel[1] : b;
    let nt = t + dt * speed;
    if (nt >= end) {
      if ($<HTMLInputElement>('loop').checked) nt = sel ? sel[0] : a;
      else { nt = end; playing = false; updatePlayBtn(); }
    }
    t = nt;
    panels.forEach((p) => p.tick(t));
    drawTimeline();
  }
  if (src && isLive() && playing && now - liveTick > 250) {
    liveTick = now;
    const [, b] = src.range();
    const win = Number($<HTMLSelectElement>('live-win').value);
    if (liveFollow) { t = b; view = [Math.max(0, b - win), b]; }
    panels.forEach((p) => {
      const lr = (p as unknown as { liveRefresh?: () => void }).liveRefresh;
      if (lr && !(p.cfg.type === 'stats' && Math.floor(now / 250) % 8)) lr.call(p);
      p.tick(t);
    });
    drawTimeline();
  }
  requestAnimationFrame(frame);
}

/** ตั้งช่วงที่เลือก (สถิติ/export) แล้วคำนวณสถิติใหม่ */
function setSel(v: [number, number] | null) {
  sel = v && v[1] - v[0] >= 0.05 ? v : null;
  drawTimeline();
  panels.forEach((p) => { if (p.cfg.type === 'stats') void p.reload(); p.tick(t + 1e-6); });
}

// ============================================================================ แถบเวลา
const scrubCv = $<HTMLCanvasElement>('scrub-cv');
function tlRange(): [number, number] { return src ? src.range() : [0, 1]; }
function drawTimeline() {
  const c = scrubCv, w = c.clientWidth, h = c.clientHeight, dpr = devicePixelRatio || 1;
  if (!w) return;
  if (c.width !== Math.round(w * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
  const g = c.getContext('2d')!;
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  const [a, b] = tlRange();
  const X = (v: number) => ((v - a) / Math.max(1e-9, b - a)) * w;
  g.fillStyle = 'rgba(255,255,255,0.05)'; g.fillRect(0, h / 2 - 3, w, 6);
  if (view) { g.fillStyle = 'rgba(46,230,200,0.18)'; g.fillRect(X(view[0]), 2, Math.max(2, X(view[1]) - X(view[0])), h - 4); }
  if (sel) { g.fillStyle = 'rgba(255,196,92,0.28)'; g.fillRect(X(sel[0]), 0, Math.max(2, X(sel[1]) - X(sel[0])), h); }
  g.fillStyle = 'rgba(178,140,255,0.8)';
  for (const e of timelineEvents) g.fillRect(X(e.t), h - 7, 1.5, 6);
  g.fillStyle = 'rgba(46,230,200,0.75)'; g.fillRect(0, h / 2 - 3, X(t), 6);
  const x = X(t);
  g.fillStyle = '#ff6b81'; g.fillRect(x - 1, 0, 2, h);
  g.beginPath(); g.arc(x, h / 2, 6, 0, Math.PI * 2); g.fill();
  $('tlabel').textContent = isLive() && liveFollow ? `LIVE ${fmtTime(t)}` : fmtTime(t);
  $('tend').textContent = fmtTime(b, false);
  $('sel-info').textContent = sel ? `ช่วง ${fmtTime(sel[0])}–${fmtTime(sel[1])} (${(sel[1] - sel[0]).toFixed(2)} s)` : '';
}

async function refreshTimelineEvents() {
  if (!src) return;
  const topics = new Set(panels.flatMap((p) => (p.cfg.type === 'log' ? p.cfg.topics ?? [] : [])));
  timelineEvents = (await Promise.all([...topics].map((tp) => src!.events(tp).catch(() => [])))).flat();
  drawTimeline();
}

(() => {
  let mode: 'seek' | 'sel' | null = null, anchor = 0;
  const valAt = (e: PointerEvent) => {
    const r = scrubCv.getBoundingClientRect(); const [a, b] = tlRange();
    return a + ((e.clientX - r.left) / r.width) * (b - a);
  };
  scrubCv.addEventListener('pointerdown', (e) => {
    if (!src) return;
    scrubCv.setPointerCapture(e.pointerId);
    if (e.shiftKey) { mode = 'sel'; anchor = valAt(e); sel = [anchor, anchor]; drawTimeline(); }
    else { mode = 'seek'; seek(valAt(e)); }
  });
  scrubCv.addEventListener('pointermove', (e) => {
    if (mode === 'seek') seek(valAt(e));
    else if (mode === 'sel') { const v = valAt(e); sel = [Math.min(anchor, v), Math.max(anchor, v)]; drawTimeline(); panels.forEach((p) => p.tick(t + 1e-6)); }
  });
  scrubCv.addEventListener('pointerup', () => {
    if (mode === 'sel') setSel(sel);
    mode = null; drawTimeline();
  });
  scrubCv.addEventListener('dblclick', () => setSel(null));
  new ResizeObserver(() => drawTimeline()).observe(scrubCv);
})();

// ============================================================================ export
function download_blob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  download(url, name);
  window.setTimeout(() => URL.revokeObjectURL(url), 10000);
}

function exportRange(kind: string): [number | null, number | null] {
  if (kind === 'sel' && sel) return sel;
  if (kind === 'view' && view) return view;
  return [null, null];
}

async function exportSignals(signals: Signal[], fmt: string, range: [number | null, number | null] = view ?? [null, null],
  merged = false, rate: number | null = null, wholeTopics: string[] = []) {
  if (!src) return;
  const by = new Map<string, string[]>();
  for (const s of signals) by.set(s.topic, [...(by.get(s.topic) ?? []), s.field]);
  for (const tp of wholeTopics) by.set(tp, []);
  if (!by.size) { toast('ยังไม่ได้เลือกข้อมูล', true); return; }
  const specs = [...by.entries()];
  if (src.kind === 'bag') {
    toast('กำลังสร้างไฟล์…');
    try {
      const { blob, name } = await api.export({ id: (src as BagSource).meta.id, specs, fmt, t0: range[0], t1: range[1], merged, rate });
      download_blob(blob, name);
      toast(`ดาวน์โหลด ${name} (${(blob.size / 1024).toFixed(0)} KB)`);
    } catch (e) { toast(`export ไม่ได้: ${(e as Error).message}`, true); }
    return;
  }
  // LIVE: สร้างไฟล์จาก buffer ในเบราว์เซอร์
  if (fmt === 'mat') { toast('โหมด LIVE export .mat ไม่ได้ — ให้อัด bag แล้วเปิดไฟล์เพื่อ export .mat', true); return; }
  const live = src as LiveSource;
  const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
  if (fmt === 'json') {
    const out = specs.map(([tp, fields]) => {
      const f = fields.length ? fields : live.allFields(tp);
      const d = live.dump(tp, f, range[0], range[1]);
      return { topic: tp, fields: f, t: d.rows.map((r) => r[0]), data: f.map((_, i) => d.rows.map((r) => r[i + 1])), events: d.events };
    });
    download_blob(new Blob([JSON.stringify({ start_unix: live.startUnix(), topics: out })], { type: 'application/json' }), `live_${stamp}.json`);
    return;
  }
  for (const [tp, fields] of specs) {
    const f = fields.length ? fields : live.allFields(tp);
    const d = live.dump(tp, f, range[0], range[1]);
    const lines = [['t', 't_unix', ...f].join(',')];
    for (const r of d.rows) lines.push([r[0].toFixed(6), (r[0] + live.startUnix()).toFixed(6), ...r.slice(1).map((v) => (Number.isFinite(v) ? String(+v.toPrecision(9)) : ''))].join(','));
    if (!f.length && d.events.length) {
      lines.length = 0; lines.push('t,t_unix,text,level');
      for (const e of d.events) lines.push(`${e.t.toFixed(6)},${(e.t + live.startUnix()).toFixed(6)},"${e.text.replace(/"/g, '""')}",${e.level ?? ''}`);
    }
    download_blob(new Blob(['﻿' + lines.join('\n')], { type: 'text/csv' }), `live_${tp.replace(/\W+/g, '_')}_${stamp}.csv`);
  }
}

function openExport() {
  const dlg = $<HTMLDialogElement>('export-dlg');
  const sigs = ctx.plotSignals();
  $('ex-nsig').textContent = String(sigs.length);
  $('ex-sel').textContent = sel ? `${fmtTime(sel[0])}–${fmtTime(sel[1])}` : '(Shift+ลากบนแถบเวลา)';
  $('ex-note').textContent = isLive() ? 'โหมด LIVE: export จาก buffer ในเบราว์เซอร์ (CSV/JSON) — ต้องการ .mat ให้อัด bag ก่อน' :
    'ข้อมูลเต็มความละเอียดจากไฟล์ (ไม่ใช่ค่าที่ย่อเพื่อวาดกราฟ)';
  dlg.showModal();
  dlg.onclose = () => {
    if (dlg.returnValue !== 'ok') return;
    const fd = new FormData(dlg.querySelector('form')!);
    const what = fd.get('what'), fmt = String(fd.get('fmt')), range = exportRange(String(fd.get('range')));
    const merged = $<HTMLInputElement>('ex-merged').checked;
    const rate = merged ? Number($<HTMLInputElement>('ex-rate').value) || null : null;
    if (what === 'topics') void exportSignals([], fmt, range, merged, rate, [...checked]);
    else void exportSignals(sigs, fmt, range, merged, rate);
  };
}

async function exportReport() {
  const imgs: HTMLCanvasElement[] = [];
  for (const p of panels) {
    const c = await p.renderForExport(true).catch(() => null);
    if (c) imgs.push(c);
  }
  if (!imgs.length) { toast('ไม่มีกราฟให้บันทึก', true); return; }
  const cols = imgs.length > 1 ? 2 : 1, cw = 1600, scale = (c: HTMLCanvasElement) => cw / c.width;
  const rows: HTMLCanvasElement[][] = [];
  for (let i = 0; i < imgs.length; i += cols) rows.push(imgs.slice(i, i + cols));
  const rowH = rows.map((r) => Math.max(...r.map((c) => c.height * scale(c))));
  const out = document.createElement('canvas');
  out.width = cw * cols; out.height = 70 + rowH.reduce((a, b) => a + b, 0);
  const g = out.getContext('2d')!;
  g.fillStyle = '#fff'; g.fillRect(0, 0, out.width, out.height);
  g.fillStyle = '#111'; g.font = '600 30px "Noto Sans Thai", sans-serif';
  g.fillText(`${src?.label ?? ''}  ·  ${new Date().toLocaleString('th-TH')}${sel ? `  ·  ช่วง ${fmtTime(sel[0])}–${fmtTime(sel[1])}` : ''}`, 24, 45);
  let y = 70;
  rows.forEach((r, ri) => {
    r.forEach((c, ci) => g.drawImage(c, ci * cw, y, cw, c.height * scale(c)));
    y += rowH[ri];
  });
  download(out.toDataURL('image/png'), `report_${(src?.label ?? 'analyzer').replace(/\W+/g, '_')}.png`);
}

// ============================================================================ อัด bag
let recTimer: number | undefined;
function renderRecord(st: RecordStatus) {
  const btn = $<HTMLButtonElement>('rec-btn');
  btn.textContent = st.active ? '■ หยุดอัด' : '⏺ เริ่มอัด';
  btn.classList.toggle('on', st.active);
  $('rec-box').classList.toggle('active', st.active);
  $('rec-st').textContent = st.active
    ? (st.recording ? `● ${fmtTime(st.elapsed ?? 0, false)} · ${st.size_mb ?? 0} MB` : '⏳ กำลังเริ่ม… (รอสักครู่ก่อนเริ่มทดลอง)')
    : st.name ? `ล่าสุด: ${st.name}` : '';
  window.clearTimeout(recTimer);
  if (st.active) recTimer = window.setTimeout(() => api.record().then(renderRecord).catch(() => undefined), 1000);
}

async function toggleRecord() {
  try {
    const st = await api.record();
    if (st.active) {
      toast('กำลังปิดไฟล์…');
      const done = await api.recordStop();
      renderRecord(done);
      await loadBags();
      const item = bags.find((b) => done.path && done.path.endsWith(b.rel));
      toast(`อัดเสร็จ: ${done.name}${item ? ' — คลิกในรายการเพื่อเปิดดู' : ''}`);
      return;
    }
    const mode = $<HTMLSelectElement>('rec-mode').value;
    const topics = mode === 'sel' ? [...checked] : [];
    if (mode === 'sel' && !topics.length) { toast('ติ๊ก topic ในรายการก่อน (โหมด LIVE)', true); return; }
    const s = await api.recordStart({ name: $<HTMLInputElement>('rec-name').value, topics, exclude_images: mode === 'noimg', max_duration: 0 });
    renderRecord(s);
    toast(`เริ่มอัด → ${s.name}`);
  } catch (e) { toast(`อัดไม่ได้: ${(e as Error).message}`, true); }
}

// ============================================================================ UI อื่นๆ
let toastTimer: number | undefined;
function toast(msg: string, bad = false) {
  const el = $('toast');
  el.textContent = msg; el.hidden = false;
  el.className = `toast${bad ? ' bad' : ''}`;
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => { el.hidden = true; }, bad ? 6000 : 3000);
}

function wire() {
  $('bag-list').addEventListener('click', (e) => {
    const id = (e.target as HTMLElement).closest<HTMLElement>('.bag')?.dataset.id;
    if (id) void openBag(id);
  });
  $('bag-list').addEventListener('contextmenu', (e) => {
    const el = (e.target as HTMLElement).closest<HTMLElement>('.bag');
    if (!el) return;
    e.preventDefault();
    const b = bags.find((x) => x.id === el.dataset.id)!;
    bagMenu(b, e.clientX, e.clientY);
  });
  $('bag-filter').addEventListener('input', renderBags);
  $('refresh-bags').addEventListener('click', () => void loadBags());
  $('live-btn').addEventListener('click', openLive);
  $('field-filter').addEventListener('input', renderTopics);
  $('topic-list').addEventListener('click', (e) => {
    const el = e.target as HTMLElement;
    const tp = el.closest<HTMLElement>('.tp')?.dataset.topic;
    if (!tp) return;
    if (el.classList.contains('tp-chk')) { (el as HTMLInputElement).checked ? checked.add(tp) : checked.delete(tp); return; }
    const open = el.closest<HTMLElement>('[data-open]')?.dataset.open as PanelType | undefined;
    if (open) { addPanel(open === 'log' ? { type: 'log', topics: [tp] } : { type: open, topic: tp }); return; }
    const fld = el.closest<HTMLElement>('.fld[data-field]');
    if (fld) { addSignalToActive({ topic: tp, field: fld.dataset.field! }); return; }
    if (el.closest('.tp-row')) void toggleTopic(tp);
  });
  $('add-menu').innerHTML = (Object.keys(PANEL_TITLE) as PanelType[]).map((k) => `<button data-t="${k}">${PANEL_TITLE[k]}</button>`).join('');
  $('add-menu').addEventListener('click', (e) => {
    const k = (e.target as HTMLElement).dataset.t as PanelType | undefined;
    if (!k || !src) return;
    const first = (kind: string) => src!.topics().find((x) => kindOfType(x.type) === kind)?.name;
    const cfg: PanelConfig = { type: k };
    if (k === 'plot') cfg.signals = [];
    if (k === 'scan') cfg.topic = first('scan');
    if (k === 'image') cfg.topic = first('image');
    if (k === 'map') cfg.topic = first('map');
    if (k === 'xy') cfg.topic = ['/odom', '/amcl_pose', '/odometry/filtered'].find((n) => src!.topics().some((x) => x.name === n));
    if (k === 'msg') cfg.topic = src.topics()[0]?.name;
    if (k === 'log') cfg.topics = src.topics().filter((x) => kindOfType(x.type) === 'events').map((x) => x.name).slice(0, 3);
    addPanel(cfg);
    $('add-menu').classList.remove('open');
  });
  $('add-btn').addEventListener('click', () => $('add-menu').classList.toggle('open'));
  document.addEventListener('pointerdown', (e) => { if (!(e.target as HTMLElement).closest('.dd')) $('add-menu').classList.remove('open'); });
  const layoutSel = $<HTMLSelectElement>('layout');
  try { layoutSel.value = localStorage.getItem('luna.analyzer.cols') ?? '2'; } catch { /* ignore */ }
  const applyCols = () => { $('grid').style.setProperty('--cols', layoutSel.value); panels.forEach((p) => window.setTimeout(() => p.resize(), 30)); };
  layoutSel.addEventListener('change', () => { try { localStorage.setItem('luna.analyzer.cols', layoutSel.value); } catch { /* ignore */ } applyCols(); });
  applyCols();
  $('export-btn').addEventListener('click', openExport);
  $('report-btn').addEventListener('click', () => void exportReport());
  $('help-btn').addEventListener('click', () => $<HTMLDialogElement>('help-dlg').showModal());
  $('rec-btn').addEventListener('click', () => void toggleRecord());
  $('play').addEventListener('click', play);
  $('step-b').addEventListener('click', () => seek(t - 1));
  $('step-f').addEventListener('click', () => seek(t + 1));
  $('speed').addEventListener('change', () => { speed = Number($<HTMLSelectElement>('speed').value); });
  $('live-win').addEventListener('change', () => { (src as LiveSource)?.setRetention?.(Number($<HTMLSelectElement>('live-win').value) * 3); });
  document.addEventListener('keydown', (e) => {
    if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement || document.querySelector('dialog[open]')) return;
    const big = e.shiftKey ? 10 : 1;
    if (e.code === 'Space') { e.preventDefault(); play(); }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); seek(t - big); }
    else if (e.key === 'ArrowRight') { e.preventDefault(); seek(t + big); }
    else if (e.key === 'Home') seek(tlRange()[0]);
    else if (e.key === 'End') seek(tlRange()[1]);
    else if (e.key === '[' || e.key === ']') {
      const s = $<HTMLSelectElement>('speed'); const i = s.selectedIndex + (e.key === ']' ? 1 : -1);
      if (i >= 0 && i < s.options.length) { s.selectedIndex = i; speed = Number(s.value); toast(`ความเร็ว ×${speed}`); }
    } else if (e.key.toLowerCase() === 'l') openLive();
  });
}

function bagMenu(b: BagListItem, x: number, y: number) {
  document.querySelector('.ctx-menu')?.remove();
  const m = document.createElement('div');
  m.className = 'ctx-menu';
  m.style.left = `${x}px`; m.style.top = `${y}px`;
  m.innerHTML = `<button data-a="open">เปิดดู</button><button data-a="zip">⬇ ดาวน์โหลดไฟล์ bag (.zip)</button>` +
    (b.writable ? '<button data-a="del" class="danger">🗑 ลบ</button>' : '<span class="muted">🔒 ข้อมูลเดิม: ลบจากหน้านี้ไม่ได้</span>');
  document.body.append(m);
  m.addEventListener('click', async (e) => {
    const a = (e.target as HTMLElement).dataset.a;
    m.remove();
    if (a === 'open') void openBag(b.id);
    if (a === 'zip') download(`/api/data/download?id=${b.id}`, `${b.name}.zip`);
    if (a === 'del') {
      if (!window.confirm(`ลบ ${b.rel} ถาวร?`)) return;
      try { await api.remove(b.id); toast(`ลบ ${b.name} แล้ว`); void loadBags(); } catch (err) { toast((err as Error).message, true); }
    }
  });
  window.setTimeout(() => document.addEventListener('pointerdown', function close(ev) {
    if (!m.contains(ev.target as Node)) { m.remove(); document.removeEventListener('pointerdown', close); }
  }), 0);
}

// ============================================================================ เริ่ม
wire();
renderTopics();
void loadBags().then(() => {
  const q = new URLSearchParams(location.search);
  const want = q.get('bag');
  if (want) { const b = bags.find((x) => x.id === want || x.name === want || x.rel === want); if (b) { void openBag(b.id); return; } }
  if (q.get('live') === '1' || !bags.length) openLive();
  else $('grid').innerHTML = `<div class="welcome"><h2>📊 Data Analyzer</h2>
    <p>เลือก <b>● LIVE</b> เพื่อดูข้อมูลจากหุ่นแบบเรียลไทม์ หรือคลิกไฟล์ bag ทางซ้ายเพื่อเล่นย้อนหลัง</p>
    <p class="muted">พบ ${bags.length} ไฟล์ · คลิกขวาที่ไฟล์เพื่อดาวน์โหลด/ลบ · กด ? ดูคีย์ลัด</p></div>`;
});
requestAnimationFrame(frame);
// สำหรับทดสอบอัตโนมัติ / ดีบักใน console
(window as unknown as { __an: unknown }).__an = {
  get t() { return t; }, get panels() { return panels.map((p) => p.cfg); }, get view() { return view; }, get sel() { return sel; },
  seek, openBag, openLive, setView, setSel,
  renderAll: async () => (await Promise.all(panels.map((p) => p.renderForExport(true).catch(() => null)))).map((c) => (c ? [c.width, c.height] : null)),
  topics: () => src?.topics().map((x) => `${x.name}:${x.hz}`),
};
