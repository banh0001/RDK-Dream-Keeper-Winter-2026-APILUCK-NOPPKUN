// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// โลกจำลอง 3D: พื้นตารางหมากรุก + กริด + fog, แสง/เงา, กล้องตามหุ่น, รอยเส้นทาง, ไอคอนแท่งเสียง
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import type { Pose2D } from './kinematics';

const NAVY = 0x070d1c;

export class World {
  readonly renderer: THREE.WebGLRenderer;
  readonly scene = new THREE.Scene();
  readonly camera: THREE.PerspectiveCamera;
  readonly controls: OrbitControls;
  /** ทุกอย่างของ ROS อยู่ใต้ node นี้ (แปลง z-up ของ ROS เป็น y-up ของ three.js) */
  readonly rosRoot = new THREE.Group();
  readonly robotFrame = new THREE.Group();   // = base_footprint
  private trail: Trail;
  readonly bars: VoiceBars;
  private followTarget = new THREE.Vector3();
  private clock = new THREE.Clock();
  private onFrame: Array<(dt: number, t: number) => void> = [];

  constructor(private host: HTMLElement) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.05;
    host.appendChild(this.renderer.domElement);

    this.scene.background = new THREE.Color(NAVY);
    this.scene.fog = new THREE.Fog(NAVY, 4, 16);

    this.camera = new THREE.PerspectiveCamera(42, 1, 0.02, 100);
    this.camera.position.set(1.6, 1.25, 1.9);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.08;
    this.controls.minDistance = 0.6;
    this.controls.maxDistance = 8;
    this.controls.maxPolarAngle = Math.PI * 0.47;   // ไม่ให้มุดใต้พื้น
    this.controls.target.set(0, 0.1, 0);

    this.rosRoot.rotation.x = -Math.PI / 2;
    this.scene.add(this.rosRoot);
    this.rosRoot.add(this.robotFrame);

    this.addLights();
    this.addFloor();
    this.trail = new Trail(this.rosRoot);
    this.bars = new VoiceBars();
    this.robotFrame.add(this.bars.sprite);

    new ResizeObserver(() => this.resize()).observe(host);
    this.resize();
    this.renderer.setAnimationLoop(() => this.frame());
  }

  addFrameCallback(cb: (dt: number, t: number) => void) { this.onFrame.push(cb); }

  private addLights() {
    this.scene.add(new THREE.HemisphereLight(0x9fc4ff, 0x0a1430, 0.9));
    const key = new THREE.DirectionalLight(0xffffff, 2.2);
    key.position.set(3, 6, 2);
    key.castShadow = true;
    key.shadow.mapSize.set(2048, 2048);
    key.shadow.camera.near = 0.5;
    key.shadow.camera.far = 20;
    const s = 3;
    Object.assign(key.shadow.camera, { left: -s, right: s, top: s, bottom: -s });
    key.shadow.radius = 6;
    key.shadow.bias = -0.0004;
    this.scene.add(key, key.target);
    this.keyLight = key;
    const rim = new THREE.DirectionalLight(0x2ee6c8, 0.9);   // แสงขอบสี teal
    rim.position.set(-4, 2.5, -3);
    this.scene.add(rim);
  }
  private keyLight!: THREE.DirectionalLight;

  private addFloor() {
    // ตารางหมากรุก 1 m สีน้ำเงินเข้มสองเฉด
    const c = document.createElement('canvas');
    c.width = c.height = 256;
    const g = c.getContext('2d')!;
    for (let i = 0; i < 2; i++) for (let j = 0; j < 2; j++) {
      g.fillStyle = (i + j) % 2 ? '#0d1a33' : '#10213f';
      g.fillRect(i * 128, j * 128, 128, 128);
    }
    const tex = new THREE.CanvasTexture(c);
    tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = 8;
    const size = 60;
    tex.repeat.set(size / 2, size / 2);
    const floor = new THREE.Mesh(
      new THREE.PlaneGeometry(size, size),
      new THREE.MeshStandardMaterial({ map: tex, roughness: 0.85, metalness: 0.05 }),
    );
    floor.receiveShadow = true;
    this.rosRoot.add(floor);   // ระนาบ XY ของ ROS = พื้น

    const grid = new THREE.GridHelper(size, size * 4, 0x2ee6c8, 0x1d3560);
    grid.rotation.x = Math.PI / 2;      // GridHelper อยู่บน XZ -> หมุนให้อยู่บน XY ของ ROS
    grid.position.z = 0.001;
    const mats = Array.isArray(grid.material) ? grid.material : [grid.material];
    for (const m of mats) { m.transparent = true; m.opacity = 0.35; m.depthWrite = false; }
    this.rosRoot.add(grid);
  }

  setRobotPose(p: Pose2D) {
    this.robotFrame.position.set(p.x, p.y, 0);
    this.robotFrame.rotation.set(0, 0, p.yaw);
    this.trail.push(p.x, p.y);
  }

  clearTrail() { this.trail.clear(); }

  /** มีแผนที่ขนาด extent เมตร -> ให้ซูมออกได้ไกลขึ้นและหมอกไม่บังแผนที่ */
  setMapExtent(extent: number) {
    const far = Math.max(16, extent * 1.5);
    const fog = this.scene.fog as THREE.Fog;
    fog.far = far; fog.near = Math.max(4, far * 0.35);
    this.controls.maxDistance = Math.max(8, Math.min(60, extent * 1.2));
    this.camera.far = Math.max(100, far * 2);
    this.camera.updateProjectionMatrix();
  }

  /** สลับมุมมองจากด้านบน (ดูแผนที่ทั้งหมด) <-> มุมเฉียงตามหุ่น */
  toggleTopView(extent: number) {
    const t = this.controls.target;
    const off = this.camera.position.clone().sub(t);
    const top = off.y > off.length() * 0.95;
    if (top) this.camera.position.set(t.x + 1.6, t.y + 1.25, t.z + 1.9);
    else {
      const h = Math.max(4, Math.min(this.controls.maxDistance, extent * 0.9 || 8));
      this.camera.position.set(t.x, t.y + h, t.z + 0.01);
    }
    this.controls.update();
  }

  private resize() {
    const w = this.host.clientWidth, h = this.host.clientHeight;
    if (!w || !h) return;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  private frame() {
    // dtReal = เวลาจริงตั้งแต่เฟรมก่อน (สำหรับจำลองการเคลื่อนที่ ต้องไม่ตัดทิ้ง ไม่งั้นระยะจะขาดเมื่อเฟรมช้า)
    const dtReal = Math.min(this.clock.getDelta(), 1.0);
    const dt = Math.min(dtReal, 0.1);          // สำหรับ animation/กล้อง
    const t = this.clock.elapsedTime;
    for (const cb of this.onFrame) cb(dtReal, t);

    // กล้องตามหุ่นแบบนุ่มๆ: เลื่อน target และกล้องไปด้วยระยะเท่ากัน (ผู้ใช้ยังหมุน/ซูมได้)
    this.robotFrame.getWorldPosition(this.followTarget);
    this.followTarget.y += 0.1;
    const delta = this.followTarget.clone().sub(this.controls.target).multiplyScalar(1 - Math.exp(-dt * 4));
    this.controls.target.add(delta);
    this.camera.position.add(delta);
    this.controls.update();

    // แสงหลักตามหุ่นเพื่อให้เงาคมตลอด
    this.keyLight.position.set(this.followTarget.x + 3, 6, this.followTarget.z + 2);
    this.keyLight.target.position.copy(this.followTarget);

    this.bars.update(dt, t);
    this.trail.fade();
    this.renderer.render(this.scene, this.camera);
  }
}

/** รอยเส้นทางจางๆ บนพื้น */
class Trail {
  private max = 1500;
  private pts: number[] = [];
  private geom = new THREE.BufferGeometry();
  private line: THREE.Line;
  private last: [number, number] | null = null;

  constructor(parent: THREE.Object3D) {
    this.geom.setAttribute('position', new THREE.Float32BufferAttribute(new Float32Array(this.max * 3), 3));
    this.geom.setAttribute('color', new THREE.Float32BufferAttribute(new Float32Array(this.max * 3), 3));
    this.line = new THREE.Line(this.geom, new THREE.LineBasicMaterial({
      vertexColors: true, transparent: true, opacity: 0.85, depthWrite: false }));
    this.line.frustumCulled = false;
    this.line.position.z = 0.004;
    parent.add(this.line);
  }

  push(x: number, y: number) {
    if (this.last && Math.hypot(x - this.last[0], y - this.last[1]) < 0.015) return;
    if (this.last && Math.hypot(x - this.last[0], y - this.last[1]) > 2) this.clear();   // กระโดด (reset odom)
    this.last = [x, y];
    this.pts.push(x, y);
    if (this.pts.length / 2 > this.max) this.pts.splice(0, 2);
    this.write();
  }

  clear() { this.pts = []; this.last = null; this.write(); }
  fade() { /* สีไล่จากจาง (เก่า) ไปสว่าง (ใหม่) คำนวณใน write() */ }

  private write() {
    const n = this.pts.length / 2;
    const pos = this.geom.getAttribute('position') as THREE.BufferAttribute;
    const col = this.geom.getAttribute('color') as THREE.BufferAttribute;
    const bg = new THREE.Color(0x10213f), hi = new THREE.Color(0x2ee6c8), c = new THREE.Color();
    for (let i = 0; i < n; i++) {
      pos.setXYZ(i, this.pts[2 * i], this.pts[2 * i + 1], 0);
      c.copy(bg).lerp(hi, Math.pow((i + 1) / n, 1.6) * 0.9);
      col.setXYZ(i, c.r, c.g, c.b);
    }
    pos.needsUpdate = col.needsUpdate = true;
    this.geom.setDrawRange(0, n);
  }
}

/** ไอคอนแท่งเสียงลอยเหนือหุ่น: ขยับตอนฟัง (ส้ม) หรือหุ่นพูด (teal) */
export class VoiceBars {
  readonly sprite: THREE.Sprite;
  private canvas = document.createElement('canvas');
  private ctx: CanvasRenderingContext2D;
  private tex: THREE.CanvasTexture;
  private mode: 'idle' | 'listen' | 'speak' | 'think' = 'idle';
  private level = 0;
  private amp = [0, 0, 0, 0, 0];

  constructor() {
    this.canvas.width = 256; this.canvas.height = 128;
    this.ctx = this.canvas.getContext('2d')!;
    this.tex = new THREE.CanvasTexture(this.canvas);
    this.tex.colorSpace = THREE.SRGBColorSpace;
    this.sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: this.tex, transparent: true, depthWrite: false }));
    this.sprite.scale.set(0.34, 0.17, 1);
    this.sprite.position.set(0, 0, 0.42);
    this.sprite.renderOrder = 10;
  }

  setMode(m: 'idle' | 'listen' | 'speak' | 'think') { this.mode = m; }
  /** ระดับเสียงจริง 0..1 (จากไมค์หรือเสียงตอบ) */
  setLevel(v: number) { this.level = Math.max(0, Math.min(1, v)); }

  update(dt: number, t: number) {
    const g = this.ctx, W = 256, H = 128;
    g.clearRect(0, 0, W, H);
    // พื้นหลังแคปซูล
    g.fillStyle = 'rgba(8,18,40,0.78)';
    g.strokeStyle = this.mode === 'listen' ? '#ff9a3c' : this.mode === 'idle' ? 'rgba(46,230,200,0.35)' : '#2ee6c8';
    g.lineWidth = 4;
    roundRect(g, 8, 18, W - 16, H - 36, 46); g.fill(); g.stroke();
    const color = this.mode === 'listen' ? '#ff9a3c' : '#2ee6c8';
    for (let i = 0; i < 5; i++) {
      let target: number;
      if (this.mode === 'idle') target = 0.12;
      else if (this.mode === 'think') target = 0.2 + 0.25 * (0.5 + 0.5 * Math.sin(t * 6 - i * 0.9));
      else target = 0.18 + (0.25 + this.level * 0.75) * (0.5 + 0.5 * Math.sin(t * (9 + i * 1.7) + i * 1.3));
      this.amp[i] += (target - this.amp[i]) * Math.min(1, dt * 14);
      const bh = 12 + this.amp[i] * 64, bw = 18, x = 64 + i * 30 - bw / 2;
      g.fillStyle = color;
      roundRect(g, x, H / 2 - bh / 2, bw, bh, 9); g.fill();
    }
    this.tex.needsUpdate = true;
    this.sprite.position.z = 0.42 + Math.sin(t * 2) * 0.012;   // ลอยขึ้นลงเบาๆ
  }
}

function roundRect(g: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  g.beginPath();
  g.moveTo(x + r, y);
  g.arcTo(x + w, y, x + w, y + h, r);
  g.arcTo(x + w, y + h, x, y + h, r);
  g.arcTo(x, y + h, x, y, r);
  g.arcTo(x, y, x + w, y, r);
  g.closePath();
}
