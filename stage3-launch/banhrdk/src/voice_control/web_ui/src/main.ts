// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
import '@fontsource/noto-sans-thai/400.css';
import '@fontsource/noto-sans-thai/600.css';
import '@fontsource/noto-sans-thai/700.css';
import './style.css';

import { World } from './scene';
import * as THREE from 'three';
import { buildFallbackRobot, loadUrdf, type RobotModel, type UrdfStats } from './robot';
import { MecanumSim, WHEELS, wheelSpeeds, type Pose2D, type Twist, type WheelName } from './kinematics';
import { RosLink, type RobotMode } from './ros';
import { VoiceLink } from './voice';
import { QUICK, Ui, quickKeyFor, type QuickCmd } from './ui';
import { LocalExecutor, runDemo } from './demo';
import { CameraCard } from './camera';
import { RdkCard } from './rdk';
import { LidarLayer, demoScan, type LidarStats, type Scan } from './lidar';
import type { StaticTf } from './ros';
import type { Intent } from './motion';
import { NavUi } from './navui';

const params = new URLSearchParams(location.search);
const DEMO = params.get('demo') === '1';

// ---------------------------------------------------------------- 3D
const world = new World(document.getElementById('viewport')!);
const ui = new Ui(onQuick);

// โมเดลสำรองแสดงทันทีตั้งแต่เริ่ม -> จอไม่ว่างระหว่างรอ URDF / mesh และเป็นตัวสำรองเมื่อ URDF ใช้ไม่ได้
const fallback = buildFallbackRobot();
let robot: RobotModel = fallback;
world.robotFrame.add(robot.object);
let robotXml = '';
let urdfStats: UrdfStats | null = null;
type ModelState = 'loading' | 'urdf' | 'fallback' | 'error';
let modelState: ModelState = 'loading';

// แกน x แดง / y เขียว / z น้ำเงิน ที่ base_footprint ไว้ตรวจว่าท่าทางตรงกับ trail
// (ชั่วคราวสำหรับดีบัก: ซ่อนด้วย ?axes=0 หรือลบบล็อกนี้)
if (params.get('axes') !== '0') {
  const axes = new THREE.AxesHelper(0.35);
  axes.position.z = 0.002;
  (axes.material as THREE.Material).depthTest = false;
  axes.renderOrder = 20;
  world.robotFrame.add(axes);
}

function setModelState(st: ModelState, detail = '') {
  modelState = st;
  const text = { loading: 'กำลังโหลด', urdf: 'URDF', fallback: 'fallback', error: 'error' }[st];
  const cls = st === 'urdf' ? 'ok' : st === 'error' ? 'bad' : 'warn';
  ui.chip('model-chip', `โมเดล: ${text}${detail ? ' · ' + detail : ''}`, cls);
}
setModelState('loading');
ui.caption('โมเดลแมคคานัมสำรอง · กำลังรอ robot_description…');

function showRobot(m: RobotModel) {
  if (robot === m) return;
  world.robotFrame.remove(robot.object);
  robot = m;
  world.robotFrame.add(robot.object);
}

async function useUrdf(xml: string, from: string) {
  if (!xml || xml === robotXml) return;
  robotXml = xml;
  setModelState('loading', 'mesh');
  ui.caption(`โมเดลจาก ${from} · กำลังโหลด mesh… (ระหว่างนี้แสดงโมเดลสำรอง)`);
  try {
    const { model, stats } = await loadUrdf(xml);
    if (xml !== robotXml) {   // มี URDF ใหม่กว่ามาระหว่างโหลด -> ทิ้งผลของอันเก่า
      console.log('[URDF] ทิ้งผลโหลดของ URDF เก่า (มีตัวใหม่กว่า)');
      return;
    }
    urdfStats = stats;
    const meshesOk = stats.meshTotal === 0 || stats.meshOk > 0;
    const visible = stats.visibleMeshes > 0 && stats.bboxSize.some((v) => v > 0.01);
    if (!meshesOk || !visible) {
      console.warn('[URDF] ใช้ไม่ได้ -> แสดงโมเดลสำรอง', stats);
      showRobot(fallback);
      setModelState('error', !meshesOk ? `mesh ล้มเหลว ${stats.meshFailed.length}/${stats.meshTotal}` : 'ไม่มีรูปทรง');
      ui.caption(`โมเดลสำรอง (URDF จาก ${from} ใช้ไม่ได้ — ดู console)`);
      return;
    }
    showRobot(model);
    setModelState('urdf', stats.meshFailed.length ? `mesh ขาด ${stats.meshFailed.length}` : '');
    const name = (model.object as unknown as { robotName?: string }).robotName ?? 'URDF';
    ui.caption(`โมเดล ${name} · ${from}`);
  } catch (e) {
    if (xml !== robotXml) return;
    console.error('[URDF] parse ไม่ได้ -> แสดงโมเดลสำรอง', e);
    showRobot(fallback);
    setModelState('error', 'parse URDF ไม่ได้');
    ui.caption(`โมเดลสำรอง (parse URDF จาก ${from} ไม่ได้)`);
  }
}

// 3 วินาทีแล้วยังไม่ได้ URDF -> ประกาศว่าใช้ fallback (โมเดลสำรองแสดงอยู่แล้วตั้งแต่ต้น)
window.setTimeout(() => {
  if (!robotXml && modelState === 'loading') {
    console.warn('[URDF] 3 s แล้วยังไม่ได้ URDF -> ใช้โมเดลแมคคานัมสำรอง');
    setModelState('fallback');
    ui.caption('โมเดลแมคคานัมสำรอง (ยังไม่ได้ robot_description)');
  }
}, 3000);

// ---------------------------------------------------------------- ไลดาร์
const lidar = new LidarLayer();
world.robotFrame.add(lidar.group);
let lidarStats: LidarStats | null = null;
let staticTf: StaticTf = new Map();
let sensorSource = '';
const lidarChip = document.getElementById('lidar-chip') as HTMLButtonElement;

/** ตำแหน่งไลดาร์เทียบ base_footprint: 1) link ใน URDF  2) /tf_static  3) ค่าเริ่มต้นสูง 15 cm */
function sensorMatrix(frame: string): [THREE.Matrix4, string] {
  const links = (robot.object as unknown as { links?: Record<string, THREE.Object3D> }).links;
  const root = world.robotFrame;
  const relToRoot = (o: THREE.Object3D) => {
    root.updateMatrixWorld(true);
    return new THREE.Matrix4().copy(root.matrixWorld).invert().multiply(o.matrixWorld);
  };
  if (robot.source === 'urdf' && links?.[frame]) return [relToRoot(links[frame]), `URDF link "${frame}"`];
  // ไล่ /tf_static จาก frame ขึ้นไปจนถึง base_footprint หรือ base_link
  let m = new THREE.Matrix4(), cur = frame, hops = 0;
  while (staticTf.has(cur) && hops++ < 10) {
    const e = staticTf.get(cur)!;
    const tm = new THREE.Matrix4().compose(new THREE.Vector3(...e.t), new THREE.Quaternion(...e.q), new THREE.Vector3(1, 1, 1));
    m = tm.multiply(m);
    cur = e.parent;
    if (cur === 'base_footprint') return [m, `tf_static ${frame}→base_footprint`];
    if (cur === 'base_link') {
      const bl = robot.source === 'urdf' ? links?.base_link : undefined;
      return [bl ? relToRoot(bl).multiply(m) : m, `tf_static ${frame}→base_link`];
    }
  }
  return [new THREE.Matrix4().makeTranslation(0, 0, 0.15), 'ค่าเริ่มต้น (สูง 15 cm)'];
}

function onScan(scan: Scan) {
  if (!lidar.visible) return;
  const frame = (scan.header?.frame_id ?? 'laser').replace(/^\//, '');
  const [m, src] = sensorMatrix(frame);
  if (src !== sensorSource) { sensorSource = src; console.log(`[LiDAR] ตำแหน่งไลดาร์จาก ${src}`); }
  lidar.setSensorPose(m);
  lidarStats = lidar.update(scan);
  const near = lidarStats.nearest;
  lidarChip.textContent = near === null
    ? `LiDAR ${lidarStats.hz.toFixed(0)} Hz · ไม่มีวัตถุ`
    : `LiDAR · ใกล้สุด ${near.toFixed(2)} m (${lidarStats.nearestDir})`;
  lidarChip.className = 'chip chip-btn ' + (near !== null && near < 0.3 ? 'bad' : near !== null && near < 0.6 ? 'warn' : 'ok');
}

function toggleLidar() {
  lidar.setVisible(!lidar.visible);
  lidarChip.classList.toggle('off', !lidar.visible);
  if (!lidar.visible) lidarChip.textContent = 'LiDAR: ซ่อน';
}
lidarChip.addEventListener('click', toggleLidar);
world.addFrameCallback(() => {
  lidar.tick();
  if (lidar.visible && lidarStats && lidar.stale) {
    lidarChip.textContent = 'LiDAR: ไม่มีข้อมูล /scan';
    lidarChip.className = 'chip chip-btn warn';
    lidarStats = null;
  }
});

// ---------------------------------------------------------------- แผนที่ / นำทาง
type Tab = 'voice' | 'nav' | 'rdk';
function showTab(tab: Tab) {
  document.querySelectorAll<HTMLButtonElement>('.tabs button').forEach((b) => b.classList.toggle('on', b.dataset.tab === tab));
  document.getElementById('tab-voice')!.hidden = tab !== 'voice';
  document.getElementById('tab-nav')!.hidden = tab !== 'nav';
  document.getElementById('tab-rdk')!.hidden = tab !== 'rdk';
  if (tab === 'rdk') rdk.redraw();
  try { localStorage.setItem('luna.tab', tab); } catch { /* private mode */ }
}
const rdk = new RdkCard();
rdk.onOpen = () => showTab('rdk');
const nav = new NavUi(world, () => odomPose, showTab);
{
  const want = params.get('tab') ?? localStorage.getItem('luna.tab');
  showTab(want === 'nav' || want === 'rdk' ? want : 'voice');
}

// ---------------------------------------------------------------- สถานะการเคลื่อนที่
const sim = new MecanumSim();
let mode: RobotMode = DEMO ? 'demo' : 'connecting';
let odomPose: Pose2D = { x: 0, y: 0, yaw: 0 };
let odomTwist: Twist = { vx: 0, vy: 0, wz: 0 };
let jointAngles: Partial<Record<WheelName, number>> = {};
let lastJoint = 0;
const ikAngles: Record<WheelName, number> = { front_left: 0, front_right: 0, rear_left: 0, rear_right: 0 };

const MODE_TEXT: Record<RobotMode, [string, '' | 'ok' | 'warn' | 'bad']> = {
  connecting: ['กำลังเชื่อมต่อ ROS…', 'warn'],
  preview: ['PREVIEW · จำลองจาก /cmd_vel_voice', 'warn'],
  sim: ['SIM · Gazebo /odom', 'ok'],
  real: ['REAL · หุ่นจริง /odom', 'ok'],
  demo: ['DEMO · ลำดับคำสั่งจำลอง', 'warn'],
  offline: ['ROS ไม่เชื่อมต่อ (preview)', 'bad'],
};
function setMode(m: RobotMode) {
  if ((m === 'sim' || m === 'real') !== (mode === 'sim' || mode === 'real')) world.clearTrail();
  mode = m;
  ui.chip('mode-chip', ...MODE_TEXT[m]);
}
setMode(mode);

world.addFrameCallback((dt) => {
  if (mode === 'sim' || mode === 'real') {
    world.setRobotPose(nav.robotPose(odomPose));   // บนแผนที่ (map) เมื่อมี SLAM/AMCL ไม่งั้น odom
    if (performance.now() - lastJoint < 500) {
      robot.setWheelAngles(jointAngles);
    } else {
      // ไม่มี /joint_states -> หมุนล้อจาก IK ของความเร็วใน /odom
      const w = wheelSpeeds(odomTwist);
      for (const n of WHEELS) ikAngles[n] += w[n] * dt;
      robot.setWheelAngles(ikAngles);
    }
  } else {
    demoExec.tick();
    sim.step(dt);
    world.setRobotPose(sim.pose);
    robot.setWheelAngles(sim.wheelAngle);
  }
});

// ---------------------------------------------------------------- เสียง
let currentIntent: Intent | null = null;
let speaking = false;
let speakLevel = 0;

const voice = new VoiceLink({
  onConnection(ok) {
    ui.chip('conn-chip', ok ? 'เสียง: เชื่อมต่อแล้ว' : 'เสียง: หลุดการเชื่อมต่อ', ok ? 'ok' : 'bad');
    ui.micEnabled(ok);
    ui.hint(ok ? 'กดค้างปุ่มไมค์ (หรือ Space) แล้วพูด' : 'กำลังเชื่อมต่อใหม่…');
  },
  onHello() { /* ใช้ปุ่มลัดของหน้านี้แทน */ },
  onLang(lang) { showLang(lang); },
  onAudioSent(sec, level) {
    if (level) console.log(`[MIC] ${sec.toFixed(2)} s · peak ${level.peak_db} dBFS · พูด ${level.rms_db} dBFS · clip ${((level.clip ?? 0) * 100).toFixed(1)}%`);
    if (sec > 0 && level?.advice) ui.hint(level.advice);
    if (sec > 0) { ui.step('audio', 'ok'); ui.step('text', 'active'); world.bars.setMode('think'); }
    else { ui.step('audio', 'fail'); ui.hint('ไม่ได้รับเสียง'); world.bars.setMode('idle'); }
  },
  onAsr(d) {
    if (d.state === 'missing') { ui.step('text', 'fail'); world.bars.setMode('idle'); }
    if (d.state === 'ready' && d.empty) { ui.step('text', 'fail'); ui.hint('ฟังไม่ออก ลองพูดใหม่อีกครั้ง'); world.bars.setMode('idle'); }
    if (d.state === 'loading') ui.hint('ASR กำลังโหลดโมเดล…');
    if (d.note) ui.hint(d.note);
  },
  onTts(d) {
    const el = document.getElementById('tts-src')!;
    const used = (d as { used?: string }).used;
    if (!used) return;
    el.hidden = false;
    el.className = 'tts-src' + (used === 'gtts' ? '' : ' offline');
    el.textContent = used === 'gtts'
      ? `🔊 เสียง Google${(d as { cached?: boolean }).cached ? ' · จาก cache' : ''}`
      : '🔊 เสียงออฟไลน์ (เน็ตหลุด — วรรณยุกต์อาจเพี้ยน)';
  },
  onText(text) {
    ui.heard(text);
    ui.step('text', 'ok'); ui.step('intent', 'active');
    world.bars.setMode('think');
  },
  onIntent(it) {
    if (it.text) ui.heard(it.text, it.keywords ?? []);
    ui.intent(it);
    if (it.action === 'unknown') { ui.step('intent', 'fail'); world.bars.setMode('idle'); return; }
    if (it.action === 'chat') {   // คุยอย่างเดียว ไม่มีท่าทาง
      ui.step('intent', 'ok'); ui.step('motion', 'skip');
      currentIntent = null; ui.setActiveQuick(null);
      return;
    }
    ui.step('intent', 'ok');
    ui.step('motion', it.action === 'stop' ? 'ok' : 'active');
    currentIntent = it.action === 'stop' ? null : it;
    ui.setActiveQuick(quickKeyFor(currentIntent));
  },
  onReply(text) { ui.reply(text); if (!speaking) world.bars.setMode('idle'); },
  onReplyPartial(text) { ui.reply(text + ' ▍'); world.bars.setMode('think'); },
  onStatus(s) {
    const b = s as typeof s & { target_box?: number[] | null; img_w?: number; img_h?: number; dist?: number | null; phase?: string };
    if (s.action === 'follow' || s.action === 'find') {
      camera.setTarget(s.state === 'running' ? b.target_box ?? null : null, b.img_w ?? 640, b.img_h ?? 480,
        `🎯 เป้าหมาย${b.dist ? ` · ${b.dist.toFixed(2)} m` : ''}`);
    }
    ui.status(s);
    if (s.state !== 'running') { currentIntent = null; ui.setActiveQuick(null); }
  },
  onMicLevel(level) { world.bars.setLevel(level); },
  onRecording(on) {
    ui.recording(on);
    if (on) { ui.resetSteps(); ui.step('audio', 'active'); ui.hint('กำลังฟัง… ปล่อยปุ่มเมื่อพูดจบ'); }
    world.bars.setMode(on ? 'listen' : 'think');
  },
  onSpeaking(on, level) {
    speaking = on; speakLevel = level;
    ui.speaking(on);
    if (!voice.isRecording) world.bars.setMode(on ? 'speak' : 'idle');
    if (on) world.bars.setLevel(level);
  },
  onHint(t) { ui.hint(t); },
  onYolo(d) { camera.setYolo(d); },
  onYoloStatus(d) { camera.setYoloStatus(d); },
  onRdk(d) { rdk.update(d); },
});

world.addFrameCallback((_dt, t) => {
  const synthetic = DEMO && demoPhase === 'listen' ? 0.7 : speaking ? 0.4 + speakLevel : 0;
  ui.drawWave((b) => voice.waveform(b), t, synthetic);
});

// ---------------------------------------------------------------- ปุ่ม / คีย์ลัด
function onQuick(c: QuickCmd) {
  ui.flashQuick(c.key);
  if (DEMO) {
    demoManual = true;
    if (c.stop) { demoExec.cancel(); ui.status({ state: 'stopped' }); ui.setActiveQuick(null); return; }
    ui.resetSteps(); ui.step('audio', 'skip'); ui.step('text', 'ok'); ui.step('intent', 'ok'); ui.step('motion', 'active');
    ui.heard(c.text ?? '', [c.text?.replace(/\s/g, '') ?? '']);
    ui.intent({ ...c.intent, label: c.label, source: 'keyword' });
    ui.setActiveQuick(c.key);
    void demoExec.run(c.intent).then(() => { ui.status({ state: 'done' }); ui.setActiveQuick(null); });
    return;
  }
  if (c.stop) { voice.stop(); nav.stop(); ui.step('motion', 'ok'); ui.motion('■ ส่งคำสั่งหยุดแล้ว'); return; }
  if (!voice.sendText(c.text!)) { ui.hint('ยังไม่ได้เชื่อมต่อ'); return; }
  ui.resetSteps(); ui.step('audio', 'skip'); ui.step('text', 'active');
}

const typing = () => document.activeElement instanceof HTMLInputElement;
document.addEventListener('keydown', (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === 'Escape') { if (nav.pick.kind) { nav.pick.arm(null); return; } onQuick(QUICK.find((q) => q.stop)!); return; }
  if (typing()) return;
  if (!e.repeat && !DEMO && nav.key(e.key.toUpperCase())) { e.preventDefault(); return; }
  if (e.code === 'Space') { e.preventDefault(); if (!e.repeat && !DEMO) void voice.startRecording(); return; }
  if (e.key.toUpperCase() === 'L' && !e.repeat) { toggleLidar(); return; }
  if (e.key.toUpperCase() === 'Y' && !e.repeat && !DEMO) { camera.toggleYolo(); return; }
  if (e.key.toUpperCase() === 'R' && !e.repeat) { showTab('rdk'); return; }
  const c = QUICK.find((q) => q.key === e.key.toUpperCase());
  if (c && !e.repeat) { e.preventDefault(); onQuick(c); }
});
document.addEventListener('keyup', (e) => {
  if (e.code === 'Space' && !typing() && !DEMO) { e.preventDefault(); voice.stopRecording(false); }
});

for (const id of ['mic', 'ptt']) {
  const b = document.getElementById(id)!;
  b.addEventListener('pointerdown', (e) => { e.preventDefault(); b.setPointerCapture(e.pointerId); if (!DEMO) void voice.startRecording(); });
  b.addEventListener('pointerup', () => voice.stopRecording(false));
  b.addEventListener('pointercancel', () => voice.stopRecording(true));
  b.addEventListener('contextmenu', (e) => e.preventDefault());
}
document.getElementById('stop-top')!.addEventListener('pointerdown', (e) => { e.preventDefault(); onQuick(QUICK.find((q) => q.stop)!); });

const form = document.getElementById('type-form') as HTMLFormElement;
const input = document.getElementById('type-input') as HTMLInputElement;
form.addEventListener('submit', (e) => {
  e.preventDefault();
  const text = input.value.trim();
  if (!text) return;
  input.value = '';
  input.blur();
  if (DEMO) { ui.hint('โหมด demo: ใช้ปุ่มลัดแทนการพิมพ์'); return; }
  if (voice.sendText(text)) { ui.resetSteps(); ui.step('audio', 'skip'); ui.step('text', 'active'); }
});
// ---------- ภาษาที่พูดกับหุ่น (ไทย / EN / 中文) ----------
const LANG_HINT: Record<string, string> = {
  th: 'หรือพิมพ์คำสั่ง เช่น หมุนขวา 45 องศา',
  en: 'or type a command, e.g. go to kitchen',
  zh: '或输入指令，例如 去厨房',
};
const LANG_TOAST: Record<string, string> = {
  th: 'ภาษาไทย · ใช้ Typhoon ASR',
  en: 'English · Whisper (first switch loads the model, ~1 min)',
  zh: '中文 · Whisper（第一次切换需要加载模型，约 1 分钟）',
};
function showLang(lang: string) {
  document.querySelectorAll<HTMLButtonElement>('#lang-pick button').forEach((b) => b.classList.toggle('on', b.dataset.lang === lang));
  input.placeholder = LANG_HINT[lang] ?? LANG_HINT.th;
}
document.querySelectorAll<HTMLButtonElement>('#lang-pick button').forEach((b) => b.addEventListener('click', () => {
  const lang = b.dataset.lang ?? 'th';
  if (lang === voice.lang) return;
  if (voice.setLang(lang)) ui.hint(LANG_TOAST[lang] ?? lang);
  else ui.hint('ยังไม่ได้เชื่อมต่อ');
}));

(document.getElementById('tts') as HTMLInputElement).addEventListener('change', (e) => {
  voice.ttsEnabled = (e.target as HTMLInputElement).checked;
  if (!voice.ttsEnabled) voice.stopReply();
});

// ---------------------------------------------------------------- เริ่มทำงาน
const camera = new CameraCard(!DEMO);
let yoloOn = false;
camera.onYoloChange = (on) => { yoloOn = on; voice.send({ type: 'yolo', on }); };
voice.onOpen = () => { if (yoloOn) voice.send({ type: 'yolo', on: true }); };
camera.syncYolo();   // ใช้ค่าที่จำไว้ (localStorage) ตอนเปิดหน้า
let demoPhase = '';
let demoManual = false;
const demoExec = new LocalExecutor({
  progress: (p) => ui.progress(p),
  drive: (t) => sim.command(t),
});

if (DEMO) {
  ui.chip('conn-chip', 'เสียง: ไม่ใช้ (demo)', '');
  ui.micEnabled(false);
  ui.hint('โหมดสาธิต: กดปุ่มลัด/คีย์ W A S D Q E… เพื่อควบคุมเองได้');
  void fetch('/robot_description').then((r) => (r.ok ? r.text() : ''))
    .then((x) => { if (x) void useUrdf(x, 'xacro (web_server)'); })
    .catch(() => undefined);
  window.setInterval(() => onScan(demoScan(sim.pose)), 150);   // ไลดาร์จำลอง: ห้อง 5x4 m
  void runDemo({
    phase(p, step) {
      demoPhase = p;
      if (demoManual) return;
      switch (p) {
        case 'listen':
          ui.resetSteps(); ui.step('audio', 'active'); ui.recording(true); world.bars.setMode('listen'); world.bars.setLevel(0.6);
          ui.heard('…'); ui.intent(null); ui.reply('—'); document.getElementById('intent')!.textContent = '—';
          document.getElementById('intent-src')!.hidden = true;
          break;
        case 'asr': ui.recording(false); ui.step('audio', 'ok'); ui.step('text', 'active'); world.bars.setMode('think'); break;
        case 'think': ui.heard(step.heard, step.keywords); ui.step('text', 'ok'); ui.step('intent', 'active'); break;
        case 'reply':
          ui.intent(step.intent); ui.step('intent', 'ok'); ui.reply(step.reply);
          world.bars.setMode('speak'); world.bars.setLevel(0.5);
          setTimeout(() => world.bars.setMode('idle'), 1800);
          break;
        case 'move': ui.step('motion', 'active'); ui.setActiveQuick(quickKeyFor(step.intent)); ui.motion(`กำลังทำ: ${step.reply.replace('ครับ', '')}`); break;
        case 'done': ui.status({ state: 'done' }); ui.setActiveQuick(null); break;
      }
    },
    progress: (p) => ui.progress(p),
    drive: (t) => sim.command(t),
  }, demoExec, () => !demoManual);
} else {
  voice.connect();
  const ros = new RosLink({
    onMode: setMode,
    onOdom(p, t) { odomPose = p; odomTwist = t; },
    onJointStates(a) { jointAngles = { ...jointAngles, ...a }; lastJoint = performance.now(); },
    onCmdVoice(t) { sim.command(t); },
    onRobotDescription(xml, from) { void useUrdf(xml, from); },
    onScan,
    onTfStatic(tf) { staticTf = tf; },
    onConnected(r) { nav.link.attach(r); },
  }, params.get('odom') ?? '/odom', params.get('scan') ?? '/scan');   // ?odom=/odom/unfiltered = ใช้ odom ตรงจาก Gazebo (ไม่ผ่าน EKF)
  ros.connect();
  // ไม่มี robot_description จาก ROS -> ใช้ URDF จาก xacro ของ web_server เฉพาะตอนไม่มีหุ่นต่อ (preview/offline)
  // ถ้ามีหุ่นจริงหรือ Gazebo อยู่ จะไม่เอา URDF ของหุ่นตัวอื่นมาแสดงแทน
  window.setTimeout(() => {
    if (robotXml || mode === 'sim' || mode === 'real') return;
    console.log('[URDF] ไม่มี robot_description จาก ROS -> ขอ /robot_description (xacro) จาก web_server');
    fetch('/robot_description').then((r) => (r.ok ? r.text() : ''))
      .then((x) => { if (x) void useUrdf(x, 'xacro (web_server)'); else console.warn('[URDF] web_server ไม่มี URDF'); })
      .catch((e) => console.warn('[URDF] ขอ /robot_description ไม่ได้', e));
  }, 3500);
}

// สำหรับทดสอบอัตโนมัติ/ดีบัก: window.__luna() -> สถานะหุ่นที่แสดงอยู่
(window as unknown as { __luna: () => unknown }).__luna = () => ({
  mode, robot: robot.source, modelState, urdfStats, robotZ: robot.object.position.z,
  lidar: lidarStats && { ...lidarStats, sensor: sensorSource, sensorZ: lidar.sensorHeight },
  caption: document.getElementById('caption')?.textContent,
  pose: mode === 'sim' || mode === 'real' ? odomPose : sim.pose,
  mapPose: nav.robotPose(odomPose),
  nav: nav.link.state,
});
