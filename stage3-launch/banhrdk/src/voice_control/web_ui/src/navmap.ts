// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// วาดแผนที่ (OccupancyGrid), costmap, เส้นทาง, เป้าหมาย, จุดที่บันทึก และเครื่องมือคลิก-ลากบนพื้น
import * as THREE from 'three';
import type { Pose2D } from './kinematics';
import type { Grid, Waypoint } from './nav';

type Palette = (v: number) => [number, number, number, number];

/** แผนที่ occupancy: ว่าง = ฟ้าจาง, มีสิ่งกีดขวาง = ขาวสว่าง, ไม่รู้ = โปร่งใส */
export const MAP_PALETTE: Palette = (v) =>
  v < 0 ? [0, 0, 0, 0] : v >= 65 ? [233, 242, 255, 255] : v <= 25 ? [70, 120, 200, 95] : [140, 160, 200, 120];

/** costmap: 0 โปร่งใส, ไล่ม่วง -> ส้ม, 99 (inscribed) ส้มเข้ม, 100 (lethal) แดง */
export const COST_PALETTE: Palette = (v) => {
  if (v <= 0) return [0, 0, 0, 0];
  if (v >= 100) return [255, 59, 74, 170];
  if (v >= 99) return [255, 138, 61, 150];
  const t = v / 98;
  return [Math.round(120 + 135 * t), Math.round(80 + 40 * t), Math.round(255 - 180 * t), Math.round(25 + 95 * t)];
};

export class GridLayer {
  readonly group = new THREE.Group();
  private mesh: THREE.Mesh<THREE.PlaneGeometry, THREE.MeshBasicMaterial> | null = null;
  private canvas = document.createElement('canvas');
  private tex: THREE.CanvasTexture | null = null;
  private lut: Uint8ClampedArray;
  grid: Grid | null = null;

  constructor(parent: THREE.Object3D, palette: Palette, private z: number, private order: number) {
    parent.add(this.group);
    this.lut = new Uint8ClampedArray(4 * 256);
    for (let v = -128; v < 128; v++) this.lut.set(palette(v), 4 * (v & 0xff));
  }

  set(g: Grid | null) {
    this.grid = g;
    if (!g) { this.group.visible = false; return; }
    const { width: w, height: h, resolution: r } = g;
    if (this.canvas.width !== w || this.canvas.height !== h) {
      this.canvas.width = w; this.canvas.height = h;
      this.tex?.dispose();
      this.tex = null;
    }
    const ctx = this.canvas.getContext('2d')!;
    const img = ctx.createImageData(w, h);
    const px = img.data, lut = this.lut, d = g.data;
    for (let row = 0; row < h; row++) {
      // แถวบนสุดของภาพ = y มากสุดของแผนที่
      const src = (h - 1 - row) * w, dst = row * w * 4;
      for (let i = 0; i < w; i++) {
        const k = (d[src + i] & 0xff) * 4, o = dst + i * 4;
        px[o] = lut[k]; px[o + 1] = lut[k + 1]; px[o + 2] = lut[k + 2]; px[o + 3] = lut[k + 3];
      }
    }
    ctx.putImageData(img, 0, 0);
    if (!this.tex) {
      this.tex = new THREE.CanvasTexture(this.canvas);
      this.tex.magFilter = THREE.NearestFilter;
      this.tex.minFilter = THREE.LinearFilter;
      this.tex.generateMipmaps = false;
      this.tex.colorSpace = THREE.SRGBColorSpace;
      if (this.mesh) { this.mesh.material.map = this.tex; this.mesh.material.needsUpdate = true; }
    } else this.tex.needsUpdate = true;
    if (!this.mesh) {
      this.mesh = new THREE.Mesh(new THREE.PlaneGeometry(1, 1),
        new THREE.MeshBasicMaterial({ map: this.tex, transparent: true, depthWrite: false, toneMapped: false }));
      this.mesh.renderOrder = this.order;
      this.group.add(this.mesh);
    }
    this.mesh.scale.set(w * r, h * r, 1);
    // กึ่งกลางภาพ เทียบกับ origin (มุมล่างซ้ายของเซลล์ [0,0]) แล้วหมุนตาม origin.yaw
    this.mesh.position.set((w * r) / 2, (h * r) / 2, this.z);
    this.group.position.set(g.origin.x, g.origin.y, 0);
    this.group.rotation.set(0, 0, g.origin.yaw);
    this.group.visible = true;
  }

  setVisible(v: boolean) { this.group.visible = v && !!this.grid; }

  /** ขนาดแผนที่ (m) สำหรับปรับระยะกล้อง */
  get extent() { return this.grid ? Math.max(this.grid.width, this.grid.height) * this.grid.resolution : 0; }
}

export class PathLine {
  private geom = new THREE.BufferGeometry();
  readonly line: THREE.Line;
  constructor(parent: THREE.Object3D) {
    this.line = new THREE.Line(this.geom, new THREE.LineBasicMaterial({ color: 0x5cffc9, transparent: true, opacity: 0.95, depthWrite: false }));
    this.line.position.z = 0.012;
    this.line.renderOrder = 6;
    this.line.frustumCulled = false;
    parent.add(this.line);
  }
  set(pts: Array<[number, number]>) {
    const arr = new Float32Array(pts.length * 3);
    pts.forEach(([x, y], i) => { arr[i * 3] = x; arr[i * 3 + 1] = y; });
    this.geom.setAttribute('position', new THREE.BufferAttribute(arr, 3));
    this.geom.setDrawRange(0, pts.length);
    this.line.visible = pts.length > 1;
  }
}

/** ลูกศรบนพื้น (เป้าหมาย / ตำแหน่งที่กำลังลาก) */
function arrow(color: number, scale = 1): THREE.Group {
  const g = new THREE.Group();
  const mat = new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.95, depthWrite: false, side: THREE.DoubleSide });
  const ring = new THREE.Mesh(new THREE.RingGeometry(0.16 * scale, 0.2 * scale, 40), mat);
  const shape = new THREE.Shape();
  shape.moveTo(0.42 * scale, 0); shape.lineTo(0.2 * scale, 0.09 * scale); shape.lineTo(0.2 * scale, -0.09 * scale); shape.closePath();
  const head = new THREE.Mesh(new THREE.ShapeGeometry(shape), mat);
  const stem = new THREE.Mesh(new THREE.PlaneGeometry(0.2 * scale, 0.04 * scale), mat);
  stem.position.x = 0.1 * scale;
  g.add(ring, head, stem);
  g.position.z = 0.015;
  g.renderOrder = 8;
  g.traverse((o) => { o.renderOrder = 8; });
  return g;
}

export class GoalMarker {
  readonly obj = arrow(0xff8a3d);
  private pulse = 0;
  constructor(parent: THREE.Object3D) { this.obj.visible = false; parent.add(this.obj); }
  set(p: Waypoint | null) {
    this.obj.visible = !!p;
    if (p) { this.obj.position.set(p.x, p.y, 0.015); this.obj.rotation.set(0, 0, p.yaw); }
  }
  update(dt: number) {
    if (!this.obj.visible) return;
    this.pulse += dt;
    const s = 1 + 0.12 * Math.sin(this.pulse * 5);
    this.obj.scale.set(s, s, 1);
  }
}

/** หมุดจุดที่บันทึก + ชื่อ */
export class WaypointPins {
  readonly group = new THREE.Group();
  private key = '';
  constructor(parent: THREE.Object3D) { parent.add(this.group); }
  set(wps: Record<string, Waypoint>, highlight = '') {
    const key = JSON.stringify(wps) + highlight;
    if (key === this.key) return;
    this.key = key;
    for (const c of [...this.group.children]) {
      this.group.remove(c);
      c.traverse((o) => {
        const m = o as THREE.Mesh;
        m.geometry?.dispose();
        const mat = m.material as THREE.Material & { map?: THREE.Texture };
        mat?.map?.dispose(); mat?.dispose?.();
      });
    }
    for (const [name, p] of Object.entries(wps)) {
      const g = arrow(name === highlight ? 0xff8a3d : 0x9fc4ff, 0.7);
      g.position.set(p.x, p.y, 0.014);
      g.rotation.set(0, 0, p.yaw);
      const label = textSprite(name, name === highlight ? '#ffb27a' : '#d6e6ff');
      label.position.set(0, 0, 0.22);
      g.add(label);
      this.group.add(g);
    }
  }
}

function textSprite(text: string, color: string): THREE.Sprite {
  const c = document.createElement('canvas');
  const g = c.getContext('2d')!;
  const font = '600 44px "Noto Sans Thai", system-ui, sans-serif';
  g.font = font;
  const w = Math.ceil(g.measureText(text).width) + 36;
  c.width = w; c.height = 76;
  g.font = font;
  g.fillStyle = 'rgba(8,18,40,0.82)';
  g.strokeStyle = color; g.lineWidth = 3;
  g.beginPath(); g.roundRect(2, 2, w - 4, 72, 30); g.fill(); g.stroke();
  g.fillStyle = color; g.textBaseline = 'middle'; g.textAlign = 'center';
  g.fillText(text, w / 2, 40);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false, transparent: true }));
  s.scale.set((0.13 * w) / 76, 0.13, 1);
  s.renderOrder = 12;
  return s;
}

export type PickKind = 'goal' | 'pose' | 'waypoint';

/** คลิกที่พื้น = ตำแหน่ง, ลาก = ทิศ (ไม่ลาก = หันจากหุ่นไปจุดนั้น) */
export class PickTool {
  kind: PickKind | null = null;
  private start: THREE.Vector3 | null = null;
  private pointer = -1;
  private marker: THREE.Group;
  private markers: Record<PickKind, THREE.Group>;
  private ray = new THREE.Raycaster();
  private plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);

  constructor(
    private dom: HTMLElement, private camera: THREE.Camera, private root: THREE.Object3D,
    private controls: { enabled: boolean },
    private robotPose: () => Pose2D,
    private onPick: (kind: PickKind, p: Waypoint) => void,
    private onChange: (kind: PickKind | null) => void,
  ) {
    this.markers = { goal: arrow(0xff8a3d), pose: arrow(0x5cffc9), waypoint: arrow(0x9fc4ff) };
    this.marker = this.markers.goal;
    for (const m of Object.values(this.markers)) { m.visible = false; root.add(m); }
    dom.addEventListener('pointerdown', (e) => this.down(e), true);
    dom.addEventListener('pointermove', (e) => this.move(e), true);
    dom.addEventListener('pointerup', (e) => this.up(e), true);
    dom.addEventListener('pointercancel', () => this.reset(), true);
  }

  arm(kind: PickKind | null) {
    this.reset();
    this.kind = this.kind === kind ? null : kind;
    this.controls.enabled = !this.kind;
    this.dom.style.cursor = this.kind ? 'crosshair' : '';
    if (this.kind) this.marker = this.markers[this.kind];
    this.onChange(this.kind);
  }

  private ground(e: PointerEvent): THREE.Vector3 | null {
    const r = this.dom.getBoundingClientRect();
    const ndc = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    this.ray.setFromCamera(ndc, this.camera);
    const hit = new THREE.Vector3();
    if (!this.ray.ray.intersectPlane(this.plane, hit)) return null;
    return this.root.worldToLocal(hit);   // -> พิกัด ROS (frame map)
  }

  private down(e: PointerEvent) {
    if (!this.kind || e.button > 0) return;
    const p = this.ground(e);
    if (!p) return;
    e.stopPropagation(); e.preventDefault();
    this.dom.setPointerCapture(e.pointerId);
    this.pointer = e.pointerId;
    this.start = p;
    const rp = this.robotPose();
    this.place(p, Math.atan2(p.y - rp.y, p.x - rp.x));
  }

  private move(e: PointerEvent) {
    if (!this.start || e.pointerId !== this.pointer) return;
    e.stopPropagation();
    const p = this.ground(e);
    if (p && p.distanceTo(this.start) > 0.08) this.place(this.start, Math.atan2(p.y - this.start.y, p.x - this.start.x));
  }

  private up(e: PointerEvent) {
    if (!this.start || e.pointerId !== this.pointer || !this.kind) return;
    e.stopPropagation();
    const kind = this.kind;
    const out: Waypoint = { x: this.start.x, y: this.start.y, yaw: this.marker.rotation.z };
    this.reset();
    this.arm(null);
    this.onPick(kind, out);
  }

  private place(p: THREE.Vector3, yaw: number) {
    this.marker.visible = true;
    this.marker.position.set(p.x, p.y, 0.02);
    this.marker.rotation.set(0, 0, yaw);
  }

  private reset() {
    for (const m of Object.values(this.markers)) m.visible = false;
    if (this.pointer >= 0 && this.dom.hasPointerCapture(this.pointer)) this.dom.releasePointerCapture(this.pointer);
    this.start = null; this.pointer = -1;
  }
}

/** หมุดวัตถุที่กล้องจำไว้: จุดสีเหลืองอำพัน + ชื่อไทย */
export class ObjectPins {
  readonly group = new THREE.Group();
  private key = '';
  constructor(parent: THREE.Object3D) { parent.add(this.group); }
  set(objs: Array<{ id: number; th: string; x: number; y: number }>, highlight = '') {
    const key = JSON.stringify(objs) + highlight;
    if (key === this.key) return;
    this.key = key;
    for (const c of [...this.group.children]) {
      this.group.remove(c);
      c.traverse((o) => {
        const m = o as THREE.Mesh;
        m.geometry?.dispose();
        const mat = m.material as THREE.Material & { map?: THREE.Texture };
        mat?.map?.dispose(); mat?.dispose?.();
      });
    }
    for (const o of objs) {
      const hot = o.th === highlight;
      const g = new THREE.Group();
      const dot = new THREE.Mesh(new THREE.CircleGeometry(0.09, 24),
        new THREE.MeshBasicMaterial({ color: hot ? 0xff8a3d : 0xffc45c, transparent: true, opacity: 0.95, depthWrite: false }));
      const ring = new THREE.Mesh(new THREE.RingGeometry(0.12, 0.15, 32),
        new THREE.MeshBasicMaterial({ color: 0xffc45c, transparent: true, opacity: 0.5, depthWrite: false }));
      dot.renderOrder = ring.renderOrder = 9;
      const label = textSprite(o.th, hot ? '#ffb27a' : '#ffd38a');
      label.position.set(0, 0, 0.2);
      g.add(dot, ring, label);
      g.position.set(o.x, o.y, 0.016);
      this.group.add(g);
    }
  }
}
