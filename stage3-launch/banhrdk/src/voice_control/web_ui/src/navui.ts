// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// แท็บ "แผนที่ · นำทาง": ปุ่มโหมด, บันทึก/เลือกแผนที่, เครื่องมือคลิกบนพื้น, จุดที่บันทึก, เลเยอร์
import type { World } from './scene';
import type { Pose2D } from './kinematics';
import { NavLink, compose, type NavState, type ObjectsState } from './nav';
import { COST_PALETTE, GoalMarker, GridLayer, MAP_PALETTE, ObjectPins, PathLine, PickTool, WaypointPins, type PickKind } from './navmap';

const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]!));

const MODE_TH = { idle: 'ปิด', mapping: 'สร้างแผนที่', navigation: 'นำทาง' } as const;
const STACK_TH: Record<string, [string, '' | 'ok' | 'warn' | 'bad']> = {
  off: ['ปิดอยู่', ''], starting: ['กำลังเริ่ม…', 'warn'], ready: ['พร้อม', 'ok'], stopping: ['กำลังปิด…', 'warn'],
  error: ['ผิดพลาด', 'bad'], external: ['Nav2 ภายนอก', 'ok'],
};
const PICK_HINT: Record<PickKind, string> = {
  goal: 'คลิกที่พื้นตรงจุดหมาย ลากเพื่อกำหนดทิศที่หุ่นจะหัน (Esc = ยกเลิก)',
  pose: 'คลิกตรงที่หุ่นอยู่จริงบนแผนที่ แล้วลากไปทางที่หุ่นหันหน้า',
  waypoint: 'คลิกตรงตำแหน่งที่จะปักจุด ลากเพื่อกำหนดทิศ',
};

/** ตั้งตำแหน่ง AMCL ได้ตั้งแต่ Nav2 กำลังเริ่ม (Nav2 รอ map->odom จาก AMCL ก่อนจะพร้อม) */
function poseOk(s: NavState | null): boolean {
  return !!s && ((s.mode === 'navigation' && (s.stack === 'starting' || s.stack === 'ready')) || s.stack === 'external');
}

export class NavUi {
  readonly link: NavLink;
  private map: GridLayer;
  private cost: GridLayer;
  private path: PathLine;
  private goal: GoalMarker;
  private pins: WaypointPins;
  private objPins: ObjectPins;
  private objState: ObjectsState | null = null;
  readonly pick: PickTool;
  private mapOdom: Pose2D | null = null;
  private mapOdomAt = 0;
  private state: NavState | null = null;
  private pendingMode = '';
  private goalStartDist = 0;
  private extent = 0;

  constructor(private world: World, private odomPose: () => Pose2D, private onTab: (tab: 'voice' | 'nav' | 'rdk') => void) {
    const root = world.rosRoot;
    this.map = new GridLayer(root, MAP_PALETTE, 0.003, 2);
    this.cost = new GridLayer(root, COST_PALETTE, 0.005, 3);
    this.path = new PathLine(root);
    this.goal = new GoalMarker(root);
    this.pins = new WaypointPins(root);
    this.objPins = new ObjectPins(root);
    world.addFrameCallback((dt) => this.goal.update(dt));

    this.link = new NavLink({
      onState: (s) => this.render(s),
      onMap: (g) => {
        this.map.set(g);
        this.map.setVisible($<HTMLInputElement>('layer-map').checked);
        const ext = this.map.extent;
        if (ext && Math.abs(ext - this.extent) > 1) { this.extent = ext; world.setMapExtent(ext); }
      },
      onCostmap: (g) => { this.cost.set(g); },
      onPlan: (pts) => this.path.set(pts),
      onOdomInMap: (p) => { this.mapOdom = p; this.mapOdomAt = performance.now(); },
      onObjects: (s) => { this.objState = s; this.renderObjects(); },
    });

    this.pick = new PickTool(world.renderer.domElement, world.camera, root, world.controls,
      () => this.robotPose(this.odomPose()),
      (kind, p) => this.picked(kind, p),
      (kind) => {
        for (const [id, k] of [['tool-goal', 'goal'], ['tool-pose', 'pose'], ['tool-wp', 'waypoint']] as const) {
          $(id).classList.toggle('armed', kind === k);
        }
        $('tool-hint').textContent = kind ? PICK_HINT[kind] : '';
      });

    this.bindDom();
  }

  /** pose ในโลก 3D (frame map ถ้ามี map->odom ล่าสุด ไม่งั้น = odom) */
  robotPose(odom: Pose2D): Pose2D {
    if (this.mapOdom && performance.now() - this.mapOdomAt < 2000) return compose(this.mapOdom, odom);
    return odom;
  }

  /** ปุ่มหยุด (X/Esc/หยุดบนมือถือ) — nav_node ฟัง /voice/stop อยู่แล้ว ส่งซ้ำผ่าน /nav/cmd กันพลาด */
  stop() {
    if (this.pick.kind) { this.pick.arm(null); return; }
    if (this.state?.goal) this.link.send({ op: 'cancel' });
  }

  key(k: string): boolean {
    if (k === 'G') { this.arm('goal'); return true; }
    if (k === 'P') { this.arm('pose'); return true; }
    if (k === 'T') { this.world.toggleTopView(this.extent); return true; }
    return false;
  }

  private arm(kind: PickKind) {
    const s = this.state;
    const navOk = s && (s.stack === 'ready' || s.stack === 'external');
    if (kind === 'goal' && !navOk) { this.msg('⚠ เปิดโหมด "สร้างแผนที่" หรือ "นำทาง" ก่อน'); return; }
    if (kind === 'pose' && !poseOk(s)) {
      this.msg('⚠ ตั้งตำแหน่งหุ่นได้เฉพาะโหมดนำทาง (โหมดสร้างแผนที่ SLAM หาตำแหน่งเอง)'); return;
    }
    if (kind === 'waypoint' && !this.map.grid) { this.msg('⚠ ยังไม่มีแผนที่'); return; }
    this.onTab('nav');
    this.pick.arm(kind);
  }

  private picked(kind: PickKind, p: { x: number; y: number; yaw: number }) {
    const r = (v: number) => Math.round(v * 1000) / 1000;
    const pose = { x: r(p.x), y: r(p.y), yaw: r(p.yaw) };
    if (kind === 'goal') this.send({ op: 'goal', ...pose });
    else if (kind === 'pose') this.send({ op: 'initial_pose', ...pose });
    else {
      const name = window.prompt('ชื่อจุดนี้ (เช่น ห้องครัว, โต๊ะ 1)')?.trim();
      if (name) this.send({ op: 'save_waypoint', name, ...pose });
    }
  }

  private send(cmd: Record<string, unknown>) {
    if (!this.link.send(cmd)) this.msg('⚠ ยังไม่ได้เชื่อมต่อ ROS');
  }

  private msg(t: string) { $('nav-msg').textContent = t; }

  private bindDom() {
    document.querySelectorAll<HTMLButtonElement>('.tabs button').forEach((b) =>
      b.addEventListener('click', () => this.onTab(b.dataset.tab as 'voice' | 'nav' | 'rdk')));

    $('nav-modes').addEventListener('click', (e) => {
      const b = (e.target as HTMLElement).closest('button');
      if (!b) return;
      const mode = b.dataset.mode!;
      const s = this.state;
      if (s?.mode === 'mapping' && mode !== 'mapping' && s.stack === 'ready' &&
          !window.confirm('ออกจากโหมดสร้างแผนที่? ถ้ายังไม่กด "บันทึกแผนที่" แผนที่นี้จะหายไป')) return;
      const map = $<HTMLSelectElement>('nav-map').value;
      this.pendingMode = mode;
      this.send({ op: 'mode', mode, ...(mode === 'navigation' && map ? { map } : {}) });
      if (this.state) this.render(this.state);
    });

    $<HTMLSelectElement>('nav-map').addEventListener('change', (e) => {
      const map = (e.target as HTMLSelectElement).value;
      if (this.state?.mode === 'navigation' && map && map !== this.state.map) this.send({ op: 'mode', mode: 'navigation', map });
    });
    $('nav-map-del').addEventListener('click', () => {
      const name = $<HTMLSelectElement>('nav-map').value;
      if (name && window.confirm(`ลบแผนที่ "${name}" และจุดที่บันทึกบนแผนที่นี้?`)) this.send({ op: 'delete_map', name });
    });
    $('nav-save-form').addEventListener('submit', (e) => {
      e.preventDefault();
      const inp = $<HTMLInputElement>('nav-save-name');
      const name = inp.value.trim();
      if (!name) { inp.focus(); return; }
      if (this.state?.maps.includes(name) && !window.confirm(`มีแผนที่ "${name}" อยู่แล้ว เขียนทับ?`)) return;
      this.send({ op: 'save_map', name });
      inp.blur();
    });

    $('tool-goal').addEventListener('click', () => this.arm('goal'));
    $('tool-pose').addEventListener('click', () => this.arm('pose'));
    $('tool-wp').addEventListener('click', () => this.arm('waypoint'));
    $('nav-cancel').addEventListener('click', () => { this.pick.arm(null); this.send({ op: 'cancel' }); });

    $('wp-form').addEventListener('submit', (e) => {
      e.preventDefault();
      const inp = $<HTMLInputElement>('wp-name');
      const name = inp.value.trim();
      if (!name) { inp.focus(); return; }
      this.send({ op: 'save_waypoint', name });
      inp.value = ''; inp.blur();
    });
    $('wps').addEventListener('click', (e) => {
      const b = (e.target as HTMLElement).closest<HTMLButtonElement>('button');
      const name = b?.closest<HTMLElement>('li')?.dataset.name;
      if (!b || !name) return;
      if (b.classList.contains('del')) { if (window.confirm(`ลบจุด "${name}"?`)) this.send({ op: 'delete_waypoint', name }); }
      else this.send({ op: 'goto', name });
    });

    $<HTMLInputElement>('layer-map').addEventListener('change', (e) => this.map.setVisible((e.target as HTMLInputElement).checked));
    $<HTMLInputElement>('layer-cost').addEventListener('change', (e) => this.link.setCostmap((e.target as HTMLInputElement).checked));
    $<HTMLInputElement>('layer-path').addEventListener('change', (e) => this.link.setPlan((e.target as HTMLInputElement).checked));
    $('view-top').addEventListener('click', () => this.world.toggleTopView(this.extent));

    $<HTMLInputElement>('obj-enable').addEventListener('change', (e) =>
      this.link.sendObjects({ op: 'enable', on: (e.target as HTMLInputElement).checked }));
    $('objs').addEventListener('click', (e) => {
      const b = (e.target as HTMLElement).closest<HTMLButtonElement>('button');
      const li = b?.closest<HTMLElement>('li');
      const id = Number(li?.dataset.id);
      if (!b || !li || !id) return;
      if (b.classList.contains('del')) {
        if (window.confirm(`ลืมตำแหน่ง "${li.dataset.th}"?`)) this.link.sendObjects({ op: 'delete', id });
      } else this.send({ op: 'goto_object', id });
    });
  }

  private renderObjects() {
    const o = this.objState;
    const s = this.state;
    const navOk = !!s && (s.stack === 'ready' || s.stack === 'external');
    $<HTMLInputElement>('obj-enable').checked = !!o?.enabled;
    const live = $('obj-live');
    live.textContent = !o ? '' : o.active ? '· กล้องกำลังจำ' : o.enabled ? '· รอแผนที่พร้อม' : '· ปิดอยู่';
    live.className = 'obj-live' + (o?.active ? ' on' : '');
    const objs = [...(o?.objects ?? [])].sort((a, b) => a.th.localeCompare(b.th, 'th') || b.hits - a.hits);
    const going = s?.goal?.name ?? '';
    $('objs').innerHTML = objs.length
      ? objs.map((x) => `<li data-id="${x.id}" data-th="${esc(x.th)}" class="${x.th === going ? 'active' : ''}">` +
        `<b>${esc(x.th)}</b><small>เห็น ${x.hits} ครั้ง</small>` +
        `<button class="go" ${navOk ? '' : 'disabled'}>ไป</button><button class="del" title="ลืม">✕</button></li>`).join('')
      : `<li class="empty">${o?.active ? 'ขับหุ่นไปรอบๆ ให้กล้องเห็นของ (เช่น ขวด เก้าอี้ แก้ว) แล้วจะจำให้เอง' : 'เปิดโหมดสร้างแผนที่หรือนำทางก่อน กล้องถึงจะเริ่มจำ'}</li>`;
    this.objPins.set(o?.active || objs.length ? objs : [], going);
  }

  private render(s: NavState) {
    this.state = s;
    if (this.pendingMode === s.mode || s.stack === 'error') this.pendingMode = '';
    const [stackText, cls] = STACK_TH[s.stack] ?? [s.stack, ''];
    const badge = $('nav-badge');
    badge.textContent = s.stack === 'external' ? stackText : s.mode === 'idle' ? 'ปิด' : `${MODE_TH[s.mode]} · ${stackText}`;
    badge.className = 'nav-badge' + (cls ? ' ' + cls : '');
    const dot = $('nav-dot');
    dot.className = 'tab-dot' + (s.goal ? ' busy' : cls === 'ok' && s.mode !== 'idle' ? ' ready' : cls === 'warn' ? ' busy' : cls === 'bad' ? ' bad' : '');
    $('nav-mapname').textContent = s.mode === 'mapping' ? 'แผนที่ใหม่ (ยังไม่บันทึก)' : s.map ? `แผนที่: ${s.map}` : 'ยังไม่มีแผนที่';
    $('nav-msg').textContent = (s.busy ? `⏳ กำลัง${s.busy}… ` : '') + (s.message || (s.stack === 'error' ? s.stack_note : '—'));

    const switching = !!s.busy || s.stack === 'starting' || s.stack === 'stopping';
    document.querySelectorAll<HTMLButtonElement>('#nav-modes button').forEach((b) => {
      b.classList.toggle('on', b.dataset.mode === s.mode);
      b.classList.toggle('pending', b.dataset.mode === this.pendingMode && this.pendingMode !== s.mode);
      b.disabled = switching || (b.dataset.mode === 'navigation' && !s.maps.length);
    });

    // เลือกแผนที่ (ไม่ใช่ตอนสร้างแผนที่) / บันทึกแผนที่ (ตอนสร้างแผนที่)
    const sel = $<HTMLSelectElement>('nav-map');
    const keep = sel.value || s.map;
    const opts = s.maps.map((m) => `<option value="${esc(m)}">${esc(m)}</option>`).join('');
    if (sel.dataset.opts !== opts) { sel.innerHTML = opts || '<option value="">— ยังไม่มีแผนที่ —</option>'; sel.dataset.opts = opts; }
    sel.value = s.mode === 'navigation' ? s.map : s.maps.includes(keep) ? keep : s.map;
    sel.disabled = switching || !s.maps.length;
    $<HTMLButtonElement>('nav-map-del').disabled = switching || !s.maps.length;
    $('nav-map-row').hidden = s.mode === 'mapping';
    $('nav-save-form').hidden = s.mode !== 'mapping';
    document.querySelector<HTMLButtonElement>('#nav-save-form button')!.disabled = s.stack !== 'ready' || !!s.busy;

    const navOk = s.stack === 'ready' || s.stack === 'external';
    $<HTMLButtonElement>('tool-goal').disabled = !navOk;
    $<HTMLButtonElement>('tool-pose').disabled = !poseOk(s);
    $<HTMLButtonElement>('tool-wp').disabled = !navOk;
    $<HTMLButtonElement>('nav-cancel').disabled = !s.goal;
    if (this.pick.kind && !(navOk || (this.pick.kind === 'pose' && poseOk(s)))) this.pick.arm(null);

    // เป้าหมาย
    this.goal.set(s.goal);
    const box = $('goal-box');
    box.hidden = !s.goal;
    if (s.goal) {
      const f = s.feedback ?? {};
      if (s.goal_state === 'sending' || !this.goalStartDist) this.goalStartDist = f.dist ?? 0;
      this.goalStartDist = Math.max(this.goalStartDist, f.dist ?? 0);
      $('goal-name').textContent = s.goal.name ? `→ ${s.goal.name}` : `→ (${s.goal.x.toFixed(2)}, ${s.goal.y.toFixed(2)})`;
      $('goal-meta').textContent = f.dist !== undefined
        ? `เหลือ ${f.dist.toFixed(2)} m${f.eta ? ` · ~${Math.ceil(f.eta)} s` : ''}${f.recoveries ? ` · แก้ทาง ${f.recoveries}` : ''}`
        : 'กำลังวางเส้นทาง…';
      const p = this.goalStartDist > 0 && f.dist !== undefined ? 1 - f.dist / this.goalStartDist : 0;
      $('goal-bar').style.width = `${Math.round(Math.max(0, Math.min(1, p)) * 100)}%`;
    } else this.goalStartDist = 0;

    // จุดที่บันทึก
    const names = Object.keys(s.waypoints).sort((a, b) => a.localeCompare(b, 'th'));
    const active = s.goal?.name ?? '';
    $('wps').innerHTML = names.length
      ? names.map((n) => {
        const w = s.waypoints[n];
        return `<li data-name="${esc(n)}" class="${n === active ? 'active' : ''}"><b>${esc(n)}</b>` +
          `<small>${w.x.toFixed(1)}, ${w.y.toFixed(1)}</small>` +
          `<button class="go" ${navOk ? '' : 'disabled'}>ไป</button><button class="del" title="ลบ">✕</button></li>`;
      }).join('')
      : `<li class="empty">${s.mode === 'mapping' ? 'ขับไปที่จุดสำคัญแล้วกด "บันทึกตำแหน่งหุ่น"' : 'ยังไม่มีจุด — บันทึกตำแหน่งหุ่น หรือปักจุดบนแผนที่'}</li>`;
    this.pins.set(navOk || s.mode !== 'idle' ? s.waypoints : {}, active);
    this.renderObjects();
    document.querySelector<HTMLButtonElement>('#wp-form button')!.disabled = !navOk || !s.robot;
  }
}
