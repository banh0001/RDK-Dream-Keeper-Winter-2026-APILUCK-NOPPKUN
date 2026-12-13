// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// ช่องเสียง: WebSocket /ws ของ web_server (ไมค์ PCM 16 kHz, ข้อความ, STOP, เสียงตอบ WAV)
import type { Intent } from './motion';

export interface StatusMsg {
  state: 'idle' | 'running' | 'done' | 'stopped' | 'error';
  action?: string; desc?: string; progress?: number; duration?: number;
  notes?: string[]; reason?: string; id?: number;
}

export interface VoiceEvents {
  onConnection(ok: boolean): void;
  onHello(quick: string[]): void;
  /** ภาษาที่ใช้คุยกับหุ่น (th/en/zh) เปลี่ยนจากเครื่องไหนก็ได้ ทุกหน้าจอตามกัน */
  onLang?(lang: string): void;
  onAudioSent(seconds: number, level?: { peak_db?: number; rms_db?: number; clip?: number; advice?: string }): void;
  onAsr(d: { state: string; ms?: number; empty?: boolean; note?: string }): void;
  onTts(d: { state: string }): void;
  onText(text: string): void;
  onIntent(it: Intent): void;
  onReply(text: string): void;
  /** ข้อความตอบที่ AI กำลังเขียน (ยังไม่จบ ยังไม่พูด) */
  onReplyPartial?(text: string): void;
  onStatus(s: StatusMsg): void;
  onMicLevel(level: number): void;
  onRecording(on: boolean): void;
  onSpeaking(on: boolean, level: number): void;
  onHint(text: string): void;
  onYolo?(d: any): void;
  onYoloStatus?(d: any): void;
  onRdk?(d: any): void;
}

const TARGET_RATE = 16000;
const MIN_HOLD_MS = 300;
/** อัดต่ออีกนิดหลังปล่อยปุ่ม: คนมักปล่อยพร้อมพยางค์สุดท้าย */
const TAIL_MS = 250;
const PRE_ROLL_SEC = 0.35;

export class VoiceLink {
  private ws: WebSocket | null = null;
  private retry = 500;
  private audioCtx: AudioContext | null = null;
  private worklet: AudioWorkletNode | null = null;
  private analyser: AnalyserNode | null = null;
  private stream: MediaStream | null = null;
  private idleTimer: number | undefined;
  private recording = false;
  private pressed = false;
  private pressStart = 0;
  private cancelUtt = false;
  private endTimer: number | null = null;
  private tailTimer: number | null = null;
  private playCtx: AudioContext | null = null;
  private playing: AudioBufferSourceNode | null = null;
  private playAnalyser: AnalyserNode | null = null;
  serverTts = false;
  /** เรียกทุกครั้งที่เชื่อมต่อ (ใหม่) ได้ เช่น ส่งสถานะ YOLO ซ้ำ */
  onOpen?: () => void;
  ttsEnabled = true;
  lang = 'th';

  constructor(private ev: VoiceEvents) {
    const unlock = () => this.unlockPlayback();
    document.addEventListener('pointerdown', unlock, true);
    document.addEventListener('keydown', unlock, true);
    this.meterLoop();
  }

  connect() {
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const ws = new WebSocket(`${proto}//${location.host}/ws`);
    ws.binaryType = 'arraybuffer';
    this.ws = ws;
    ws.onopen = () => { this.retry = 500; this.ev.onConnection(true); this.onOpen?.(); };
    ws.onclose = () => {
      this.ev.onConnection(false);
      if (this.recording) this.stopRecording(true);
      window.setTimeout(() => this.connect(), this.retry);
      this.retry = Math.min(5000, this.retry * 2);
    };
    ws.onmessage = (e) => {
      if (e.data instanceof ArrayBuffer) { void this.playReply(e.data); return; }
      let m: any;
      try { m = JSON.parse(e.data); } catch { return; }
      const d = m.data;
      switch (m.type) {
        case 'hello':
          this.ev.onHello(m.quick_commands ?? []);
          if (m.lang) { this.lang = m.lang; this.ev.onLang?.(m.lang); }
          break;
        case 'lang': this.lang = String(d ?? 'th'); this.ev.onLang?.(this.lang); break;
        case 'audio': this.ev.onAudioSent(m.seconds ?? 0, m); break;
        case 'asr': if (d && typeof d === 'object') this.ev.onAsr(d); break;
        case 'tts':
          this.serverTts = !!(d && d.state === 'ready');
          if (d && typeof d === 'object') this.ev.onTts(d);
          break;
        case 'text': this.ev.onText(String(d ?? '')); break;
        case 'intent': if (d && typeof d === 'object') this.ev.onIntent(d); break;
        case 'reply_partial': this.ev.onReplyPartial?.(String(d ?? '')); break;
        case 'reply': this.ev.onReply(String(d ?? '')); this.speakFallback(String(d ?? '')); break;
        case 'status': if (d && typeof d === 'object' && d.state !== 'idle') this.ev.onStatus(d); break;
        case 'yolo': this.ev.onYolo?.(d); break;
        case 'yolo_status': if (d && typeof d === 'object') this.ev.onYoloStatus?.(d); break;
        case 'rdk': if (d && typeof d === 'object') this.ev.onRdk?.(d); break;
      }
    };
  }

  get connected() { return this.ws?.readyState === WebSocket.OPEN; }

  send(obj: unknown): boolean {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) { this.ws.send(JSON.stringify(obj)); return true; }
    return false;
  }

  sendText(text: string) { return this.send({ type: 'text', text }); }

  setLang(lang: string) { return this.send({ type: 'lang', lang }); }

  stop() {
    if (this.recording) this.stopRecording(true);
    this.send({ type: 'stop' });
    this.stopReply();
    if (navigator.vibrate) navigator.vibrate([60, 40, 60]);
  }

  // ---------------- ไมค์ ----------------
  private async ensureMic() {
    if (this.worklet) return;
    if (!window.isSecureContext) throw new Error('ต้องเปิดผ่าน HTTPS (หรือ localhost) ถึงจะใช้ไมค์ได้');
    // ปิด echoCancellation/noiseSuppression/AGC: ถ้าเปิด Android จะสลับเสียงทั้งเครื่องเป็นโหมดโทรศัพท์
    // (เสียงตอบของหุ่นจะเบา/อู้อี้/แปลก) — Typhoon ASR รับเสียงดิบได้ดีอยู่แล้ว
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: false },
    });
    this.stream = stream;
    this.audioCtx = new AudioContext();
    await this.audioCtx.audioWorklet.addModule('/pcm-worklet.js');
    const src = this.audioCtx.createMediaStreamSource(stream);
    this.analyser = this.audioCtx.createAnalyser();
    this.analyser.fftSize = 512;
    src.connect(this.analyser);
    this.worklet = new AudioWorkletNode(this.audioCtx, 'pcm-downsampler', {
      numberOfInputs: 1, numberOfOutputs: 0, processorOptions: { targetRate: TARGET_RATE, preRollSec: PRE_ROLL_SEC },
    });
    this.worklet.port.onmessage = (e) => {
      if (e.data instanceof ArrayBuffer) {
        if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(e.data);
      } else if (e.data?.done) {
        this.finishUtterance();
      }
    };
    src.connect(this.worklet);
  }

  async startRecording() {
    if (this.recording) return;
    this.pressed = true;
    if (this.tailTimer !== null) {   // กดใหม่ระหว่างอัดหาง -> ปิดประโยคก่อนหน้าทันที
      window.clearTimeout(this.tailTimer);
      this.tailTimer = null;
      this.worklet?.port.postMessage({ enabled: false });
      this.finishUtterance();
    }
    window.clearTimeout(this.idleTimer);
    try {
      await this.ensureMic();
      if (this.audioCtx!.state === 'suspended') await this.audioCtx!.resume();
    } catch (e) {
      this.ev.onHint('เปิดไมค์ไม่ได้: ' + (e as Error).message);
      return;
    }
    if (!this.pressed) { this.ev.onHint('อนุญาตไมค์แล้ว กดค้างอีกครั้งเพื่อพูด'); return; }
    if (!this.send({ type: 'start' })) { this.ev.onHint('ยังไม่ได้เชื่อมต่อ'); return; }
    this.recording = true;
    this.pressStart = performance.now();
    this.stopReply();
    this.ev.onRecording(true);
    if (navigator.vibrate) navigator.vibrate(30);
    this.worklet!.port.postMessage({ enabled: true });
  }

  stopRecording(cancel = false) {
    this.pressed = false;
    if (!this.recording) return;
    this.recording = false;
    this.ev.onRecording(false);
    this.cancelUtt = cancel || performance.now() - this.pressStart < MIN_HOLD_MS;
    const worklet = this.worklet!;
    const tail = this.cancelUtt ? 0 : TAIL_MS;
    if (this.tailTimer !== null) window.clearTimeout(this.tailTimer);
    if (tail) {
      this.tailTimer = window.setTimeout(() => { this.tailTimer = null; worklet.port.postMessage({ enabled: false }); }, tail);
    } else worklet.port.postMessage({ enabled: false });
    if (this.endTimer !== null) window.clearTimeout(this.endTimer);
    this.endTimer = window.setTimeout(() => this.finishUtterance(), 400 + tail);
  }

  /** ไม่ได้พูดเกิน 15 วินาที -> ปล่อยไมค์ (เลิกโหมดอัดเสียงของมือถือ เสียงตอบจะกลับมาเป็นปกติ) */
  private scheduleRelease() {
    window.clearTimeout(this.idleTimer);
    this.idleTimer = window.setTimeout(() => {
      if (this.recording || this.pressed) return;
      this.stream?.getTracks().forEach((t) => t.stop());
      void this.audioCtx?.close();
      this.stream = null; this.audioCtx = null; this.worklet = null; this.analyser = null;
    }, 15000);
  }

  private finishUtterance() {
    if (this.endTimer === null) return;
    window.clearTimeout(this.endTimer);
    this.endTimer = null;
    this.scheduleRelease();
    if (this.cancelUtt) {
      this.send({ type: 'cancel' });
      this.ev.onHint('กดค้างไว้ระหว่างพูดนะครับ');
    } else {
      this.send({ type: 'end' });
      this.ev.onHint('กำลังถอดเสียง…');
    }
  }

  get isRecording() { return this.recording; }

  // ---------------- เสียงตอบ ----------------
  private unlockPlayback() {
    try {
      if (!this.playCtx) {
        this.playCtx = new AudioContext();
        this.playAnalyser = this.playCtx.createAnalyser();
        this.playAnalyser.fftSize = 512;
        this.playAnalyser.connect(this.playCtx.destination);
      }
      if (this.playCtx.state === 'suspended') void this.playCtx.resume();
    } catch { /* ignore */ }
  }

  stopReply() {
    if (this.playing) { try { this.playing.stop(); } catch { /* ended */ } this.playing = null; }
    if ('speechSynthesis' in window) speechSynthesis.cancel();
    this.ev.onSpeaking(false, 0);
  }

  async playReply(buf: ArrayBuffer) {
    if (!this.ttsEnabled) return;
    this.unlockPlayback();
    if (!this.playCtx || !this.playAnalyser) return;
    try {
      const audio = await this.playCtx.decodeAudioData(buf.slice(0));
      this.stopReply();
      const src = this.playCtx.createBufferSource();
      src.buffer = audio;
      src.connect(this.playAnalyser);
      src.onended = () => { if (this.playing === src) { this.playing = null; this.ev.onSpeaking(false, 0); } };
      src.start();
      this.playing = src;
    } catch (e) { console.warn('เล่นเสียงตอบไม่ได้', e); }
  }

  /** เล่น WAV ที่สร้างในเครื่อง (ใช้ในโหมด demo) */
  async playUrl(url: string) {
    const r = await fetch(url);
    await this.playReply(await r.arrayBuffer());
  }

  private speakFallback(text: string) {
    if (this.serverTts || !this.ttsEnabled || !('speechSynthesis' in window) || !text) return;
    // ใช้เฉพาะเมื่อเครื่องมีเสียงภาษานั้นจริง ไม่งั้นเบราว์เซอร์จะเอาเสียงภาษาอื่นมาอ่าน (ฟังแปลก)
    const code = /[\u0E00-\u0E7F]/.test(text) ? 'th' : /[\u3400-\u9FFF]/.test(text) ? 'zh' : 'en';
    const voice = speechSynthesis.getVoices().find((v) => v.lang.toLowerCase().startsWith(code));
    if (!voice) return;
    try {
      speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = voice.lang;
      u.voice = voice;
      u.onstart = () => this.ev.onSpeaking(true, 0.5);
      u.onend = () => this.ev.onSpeaking(false, 0);
      speechSynthesis.speak(u);
    } catch { /* ไม่มีเสียงไทย */ }
  }

  // ---------------- ระดับเสียงสำหรับ waveform ----------------
  private meterLoop() {
    const buf = new Uint8Array(512);
    const rms = (a: AnalyserNode) => {
      a.getByteTimeDomainData(buf);
      let s = 0;
      for (let i = 0; i < buf.length; i++) { const v = (buf[i] - 128) / 128; s += v * v; }
      return Math.min(1, Math.sqrt(s / buf.length) * 4);
    };
    const tick = () => {
      if (this.recording && this.analyser) this.ev.onMicLevel(rms(this.analyser));
      if (this.playing && this.playAnalyser) this.ev.onSpeaking(true, rms(this.playAnalyser));
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }

  /** time-domain ของไมค์หรือเสียงตอบ สำหรับวาด waveform */
  waveform(out: Uint8Array): boolean {
    const a = this.recording ? this.analyser : this.playing ? this.playAnalyser : null;
    if (!a) return false;
    a.getByteTimeDomainData(out);
    return true;
  }
}
