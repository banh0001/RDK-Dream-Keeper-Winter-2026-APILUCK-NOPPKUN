// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// ควบคุม DOM ของ voice panel, stepper, คำสั่งลัด และ waveform
import type { Intent } from './motion';
import type { StatusMsg } from './voice';

const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;

export type Step = 'audio' | 'text' | 'intent' | 'motion';
export type StepState = 'active' | 'ok' | 'fail' | 'skip' | null;

export interface QuickCmd { key: string; label: string; text?: string; intent: Intent; stop?: boolean }

export const QUICK: QuickCmd[] = [
  { key: 'W', label: 'เดินหน้า', text: 'เดินหน้า 0.5 เมตร', intent: { action: 'move', dir: 'forward', dist: 0.5 } },
  { key: 'S', label: 'ถอย', text: 'ถอยหลัง 0.5 เมตร', intent: { action: 'move', dir: 'backward', dist: 0.5 } },
  { key: 'A', label: 'สไลด์ซ้าย', text: 'สไลด์ซ้าย 0.5 เมตร', intent: { action: 'strafe', dir: 'left', dist: 0.5 } },
  { key: 'D', label: 'สไลด์ขวา', text: 'สไลด์ขวา 0.5 เมตร', intent: { action: 'strafe', dir: 'right', dist: 0.5 } },
  { key: 'Q', label: 'หมุนซ้าย', text: 'หมุนซ้าย 90 องศา', intent: { action: 'rotate', dir: 'left', angle: 90 } },
  { key: 'E', label: 'หมุนขวา', text: 'หมุนขวา 90 องศา', intent: { action: 'rotate', dir: 'right', angle: 90 } },
  { key: 'Z', label: 'เฉียงซ้าย', text: 'เฉียงหน้าซ้าย 0.5 เมตร', intent: { action: 'diagonal', dir: 'forward_left', dist: 0.5 } },
  { key: 'C', label: 'เฉียงขวา', text: 'เฉียงหน้าขวา 0.5 เมตร', intent: { action: 'diagonal', dir: 'forward_right', dist: 0.5 } },
  { key: '1', label: 'เต้น', text: 'เต้น', intent: { action: 'dance', name: 'dance' } },
  { key: '2', label: 'ส่าย', text: 'ส่าย', intent: { action: 'dance', name: 'shake' } },
  { key: '3', label: 'วนรอบ', text: 'เต้นวงกลม', intent: { action: 'dance', name: 'circle' } },
  { key: 'X', label: 'หยุด', intent: { action: 'stop' }, stop: true },
];

/** ปุ่มลัดที่ตรงกับ intent ที่กำลังทำ (สำหรับขอบ mint) */
export function quickKeyFor(it: Pick<Intent, 'action' | 'dir' | 'name'> | null): string | null {
  if (!it) return null;
  const q = QUICK.find((c) => !c.stop && c.intent.action === it.action &&
    (it.action === 'dance' ? (c.intent.name ?? 'dance') === (it.name ?? 'dance') : c.intent.dir === it.dir));
  return q?.key ?? null;
}

export class Ui {
  private buttons = new Map<string, HTMLButtonElement>();
  private wave = $<HTMLCanvasElement>('wave');
  private waveCtx = this.wave.getContext('2d')!;
  private waveBuf = new Uint8Array(512);
  private waveMode: 'idle' | 'listen' | 'speak' = 'idle';

  constructor(onQuick: (c: QuickCmd) => void) {
    const bar = $('quickbar');
    for (const c of QUICK) {
      const b = document.createElement('button');
      b.className = 'qbtn' + (c.stop ? ' stop' : '');
      b.innerHTML = `<kbd>${c.key}</kbd><span>${c.label}</span>`;
      b.title = c.text ?? 'หยุดทันที';
      b.addEventListener('click', () => onQuick(c));
      bar.appendChild(b);
      this.buttons.set(c.key, b);
    }
  }

  // ---------- stepper ----------
  step(name: Step, state: StepState) {
    const li = document.querySelector<HTMLElement>(`#stepper li[data-step="${name}"]`);
    if (!li) return;
    li.classList.remove('active', 'ok', 'fail', 'skip');
    if (state) li.classList.add(state);
  }
  resetSteps() { (['audio', 'text', 'intent', 'motion'] as Step[]).forEach((s) => this.step(s, null)); this.progress(0); $('motion').textContent = ''; }

  // ---------- fields ----------
  heard(text: string, keywords: string[] = []) { $('heard').innerHTML = highlight(text, keywords); }
  intent(it: Intent | null) {
    const src = $('intent-src');
    if (!it || it.action === 'unknown') {
      $('intent').textContent = '❓ ไม่เข้าใจ';
      src.hidden = false; src.className = 'src unknown';
      src.textContent = it?.source === 'claude' || it?.source === 'typhoon' ? 'AI' : it?.source === 'llm' ? 'LLM' : '—';
      return;
    }
    $('intent').textContent = it.label ?? it.action;
    if (it.source) {
      src.hidden = false;
      const ai = it.source === 'claude' || it.source === 'typhoon';
      src.className = 'src ' + (it.source === 'llm' || ai ? 'llm' : 'keyword');
      src.textContent = it.source === 'claude' ? 'AI · Claude' : it.source === 'typhoon' ? 'AI · Typhoon'
        : it.source === 'llm' ? 'LLM · Qwen3' : 'KEYWORD';
    } else src.hidden = true;
  }
  reply(text: string) { $('reply').textContent = text || '—'; }
  progress(p: number) { $('bar').style.width = `${Math.round(Math.max(0, Math.min(1, p)) * 100)}%`; }
  motion(text: string) { $('motion').textContent = text; }
  hint(text: string) { $('hint').textContent = text; }

  status(s: StatusMsg) {
    if (s.state === 'running') {
      this.step('motion', 'active');
      this.progress(s.progress ?? 0);
      this.motion(`${s.action === 'follow' || s.action === 'find' ? '' : 'กำลังทำ: '}${s.desc ?? ''}${s.duration ? ` (${s.duration} s)` : ''}${s.notes?.length ? ' · ' + s.notes.join(', ') : ''}`);
    } else if (s.state === 'done') {
      this.step('motion', 'ok'); this.progress(1);
      this.motion(s.reason && (s.action === 'follow' || s.action === 'find') ? `จบแล้ว · ${s.reason}` : 'เสร็จแล้ว ✓');
    } else if (s.state === 'stopped') {
      this.step('motion', 'ok'); this.motion('■ หยุดแล้ว');
    } else if (s.state === 'error') {
      this.step('motion', 'fail'); this.motion('ผิดพลาด: ' + (s.reason ?? ''));
    }
  }

  setActiveQuick(key: string | null) {
    for (const [k, b] of this.buttons) b.classList.toggle('active', k === key);
  }
  flashQuick(key: string) {
    const b = this.buttons.get(key);
    if (!b) return;
    b.classList.add('pressed');
    window.setTimeout(() => b.classList.remove('pressed'), 150);
  }

  chip(id: 'mode-chip' | 'conn-chip' | 'model-chip' | 'lidar-chip', text: string, cls: '' | 'ok' | 'warn' | 'bad') {
    const el = $(id);
    el.textContent = text;
    el.className = 'chip' + (cls ? ' ' + cls : '');
  }
  caption(text: string) { $('caption').textContent = text; }

  recording(on: boolean) {
    $('mic').classList.toggle('rec', on);
    $('ptt').classList.toggle('rec', on);
    this.waveMode = on ? 'listen' : 'idle';
  }
  speaking(on: boolean) { if (this.waveMode !== 'listen') this.waveMode = on ? 'speak' : 'idle'; }
  micEnabled(on: boolean) { ($('mic') as HTMLButtonElement).disabled = !on; ($('ptt') as HTMLButtonElement).disabled = !on; }

  /** วาด waveform; source คืน false ถ้าไม่มีเสียงจริง (วาดเส้นนิ่ง/คลื่นสังเคราะห์) */
  drawWave(source: (buf: Uint8Array) => boolean, t: number, synthetic = 0) {
    const g = this.waveCtx, W = this.wave.width, H = this.wave.height;
    g.clearRect(0, 0, W, H);
    const color = this.waveMode === 'listen' ? '#ff8a3d' : this.waveMode === 'speak' ? '#5cffc9' : 'rgba(46,230,200,0.45)';
    g.lineWidth = 3; g.strokeStyle = color; g.shadowColor = color; g.shadowBlur = this.waveMode === 'idle' ? 0 : 10;
    g.beginPath();
    const real = source(this.waveBuf);
    for (let i = 0; i <= 96; i++) {
      const x = (i / 96) * W;
      let v: number;
      if (real) v = (this.waveBuf[Math.floor((i / 96) * (this.waveBuf.length - 1))] - 128) / 128;
      else v = synthetic * Math.sin(i * 0.35 + t * 9) * Math.sin(i * 0.07 + t * 2) * 0.8;
      const y = H / 2 + v * (H / 2 - 4);
      if (i === 0) g.moveTo(x, y); else g.lineTo(x, y);
    }
    g.stroke();
  }
}

/** ไฮไลต์ keyword ในข้อความ (keyword มาแบบไม่มีช่องว่าง -> จับคู่โดยข้ามช่องว่าง) */
export function highlight(text: string, keywords: string[]): string {
  const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]!));
  if (!text) return '—';
  const lower = text.toLowerCase();
  const marks = new Array<boolean>(text.length).fill(false);
  for (const kw of keywords) {
    if (!kw) continue;
    const pattern = [...kw].map((c) => c.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('\\s*');
    const rx = new RegExp(pattern, 'g');
    let m: RegExpExecArray | null;
    while ((m = rx.exec(lower))) {
      for (let i = m.index; i < m.index + m[0].length; i++) marks[i] = true;
      if (m[0].length === 0) rx.lastIndex++;
    }
  }
  let out = '', open = false;
  for (let i = 0; i < text.length; i++) {
    if (marks[i] && !open && text[i] !== ' ') { out += '<mark>'; open = true; }
    if (!marks[i] && open) { out += '</mark>'; open = false; }
    out += esc(text[i]);
  }
  if (open) out += '</mark>';
  return out;
}
