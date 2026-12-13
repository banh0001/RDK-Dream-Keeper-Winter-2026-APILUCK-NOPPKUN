// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// ชั้นแสดงผลไลดาร์ (sensor_msgs/LaserScan) ในเฟรมของหุ่น (พิกัด ROS: +x หน้า, +y ซ้าย, z ขึ้น)
import * as THREE from 'three';

export interface Scan {
  header?: { frame_id?: string };
  angle_min: number;
  angle_increment: number;
  range_min: number;
  range_max: number;
  ranges: Array<number | null>;
}

export interface LidarStats {
  nearest: number | null;       // m
  nearestDir: string;           // หน้า / ซ้าย / หลัง / ขวา
  nearestAngle: number;         // rad ในเฟรมหุ่น
  sectors: { front: number | null; left: number | null; back: number | null; right: number | null };
  points: number;
  hz: number;
}

const MAX_POINTS = 4096;
const NEAR = new THREE.Color(0xff3b4a), MID = new THREE.Color(0xffb347), FAR = new THREE.Color(0x2ee6c8);

/** สีตามระยะ: < 0.3 m แดง, ~0.8 m ส้ม, > 2 m เขียวอมฟ้า */
function colorFor(r: number, out: THREE.Color) {
  if (r < 0.3) return out.copy(NEAR);
  if (r < 0.8) return out.copy(NEAR).lerp(MID, (r - 0.3) / 0.5);
  if (r < 2.0) return out.copy(MID).lerp(FAR, (r - 0.8) / 1.2);
  return out.copy(FAR);
}

export class LidarLayer {
  readonly group = new THREE.Group();      // ติดกับ robotFrame (base_footprint)
  private sensor = new THREE.Group();      // ตำแหน่งไลดาร์บนหุ่น
  private points: THREE.Points;
  private fan: THREE.Mesh;
  private nearestLine: THREE.Line;
  private nearestDot: THREE.Mesh;
  private label: TextSprite;
  private rings = new THREE.Group();
  private stamps: number[] = [];
  private lastScan = 0;
  visible = true;

  constructor() {
    this.group.add(this.rings, this.sensor);
    this.sensor.position.set(0, 0, 0.15);

    // จุดเลเซอร์
    const pg = new THREE.BufferGeometry();
    pg.setAttribute('position', new THREE.Float32BufferAttribute(new Float32Array(MAX_POINTS * 3), 3));
    pg.setAttribute('color', new THREE.Float32BufferAttribute(new Float32Array(MAX_POINTS * 3), 3));
    pg.setDrawRange(0, 0);
    this.points = new THREE.Points(pg, new THREE.PointsMaterial({
      size: 0.035, vertexColors: true, sizeAttenuation: true, transparent: true, opacity: 0.95, depthWrite: false,
    }));
    this.points.frustumCulled = false;
    this.points.renderOrder = 5;

    // พื้นที่ว่างที่เลเซอร์มองเห็น (triangle fan จากตัวเซนเซอร์ วาดที่ระดับพื้น)
    const fg = new THREE.BufferGeometry();
    fg.setAttribute('position', new THREE.Float32BufferAttribute(new Float32Array(MAX_POINTS * 9), 3));
    fg.setDrawRange(0, 0);
    this.fan = new THREE.Mesh(fg, new THREE.MeshBasicMaterial({
      color: 0x2ee6c8, transparent: true, opacity: 0.07, depthWrite: false, side: THREE.DoubleSide,
    }));
    this.fan.frustumCulled = false;

    // จุดใกล้สุด
    const lg = new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3()]);
    this.nearestLine = new THREE.Line(lg, new THREE.LineBasicMaterial({ color: 0xff3b4a, transparent: true, opacity: 0.9, depthTest: false }));
    this.nearestLine.renderOrder = 15;
    this.nearestDot = new THREE.Mesh(new THREE.SphereGeometry(0.025, 16, 12),
      new THREE.MeshBasicMaterial({ color: 0xff3b4a, depthTest: false }));
    this.nearestDot.renderOrder = 16;
    this.label = new TextSprite();

    this.sensor.add(this.points, this.nearestLine, this.nearestDot, this.label.sprite);
    this.group.add(this.fan);
    this.buildRings();
    this.setNearestVisible(false);
  }

  /** ตำแหน่ง/การหมุนของไลดาร์เทียบกับ base_footprint */
  setSensorPose(m: THREE.Matrix4) {
    m.decompose(this.sensor.position, this.sensor.quaternion, this.sensor.scale);
    this.sensor.scale.set(1, 1, 1);
  }
  get sensorHeight() { return this.sensor.position.z; }

  /** scan ล่าสุดเก่ากว่า 2 วินาที */
  get stale() { return this.lastScan > 0 && performance.now() - this.lastScan > 2000; }

  setVisible(v: boolean) {
    this.visible = v;
    this.group.visible = v;
  }

  /** ไม่มี scan ใหม่เกิน 2 วินาที -> ซ่อนจุด (ข้อมูลเก่าอาจหลอกตา) */
  tick() {
    if (this.lastScan && performance.now() - this.lastScan > 2000) {
      (this.points.geometry as THREE.BufferGeometry).setDrawRange(0, 0);
      (this.fan.geometry as THREE.BufferGeometry).setDrawRange(0, 0);
      this.setNearestVisible(false);
    }
  }

  update(scan: Scan): LidarStats {
    const now = performance.now();
    this.lastScan = now;
    this.stamps.push(now);
    while (this.stamps.length && now - this.stamps[0] > 3000) this.stamps.shift();
    const hz = this.stamps.length > 1 ? (this.stamps.length - 1) / ((now - this.stamps[0]) / 1000) : 0;

    const pos = this.points.geometry.getAttribute('position') as THREE.BufferAttribute;
    const col = this.points.geometry.getAttribute('color') as THREE.BufferAttribute;
    const fanPos = this.fan.geometry.getAttribute('position') as THREE.BufferAttribute;
    const c = new THREE.Color();
    const sensorQ = this.sensor.quaternion, sensorP = this.sensor.position;
    const yawOffset = new THREE.Euler().setFromQuaternion(sensorQ, 'ZYX').z;   // มุมของไลดาร์เทียบหุ่น

    let n = 0, f = 0;
    let nearest = Infinity, nearestAngle = 0;
    const sectors = { front: Infinity, left: Infinity, back: Infinity, right: Infinity };
    let prev: [number, number] | null = null;
    const N = Math.min(scan.ranges.length, MAX_POINTS);
    for (let i = 0; i < N; i++) {
      const r = scan.ranges[i];
      const a = scan.angle_min + i * scan.angle_increment;
      if (r === null || r === undefined || !Number.isFinite(r) || r < scan.range_min || r > scan.range_max) {
        prev = null;
        continue;
      }
      const x = r * Math.cos(a), y = r * Math.sin(a);
      pos.setXYZ(n, x, y, 0);
      colorFor(r, c);
      col.setXYZ(n, c.r, c.g, c.b);
      n++;

      // fan บนพื้น (ในเฟรมหุ่น): สามเหลี่ยมจากจุดเซนเซอร์ไปยังจุดที่ติดกัน
      const wx = sensorP.x + x * Math.cos(yawOffset) - y * Math.sin(yawOffset);
      const wy = sensorP.y + x * Math.sin(yawOffset) + y * Math.cos(yawOffset);
      if (prev && f < MAX_POINTS) {
        fanPos.setXYZ(f * 3, sensorP.x, sensorP.y, 0.003);
        fanPos.setXYZ(f * 3 + 1, prev[0], prev[1], 0.003);
        fanPos.setXYZ(f * 3 + 2, wx, wy, 0.003);
        f++;
      }
      prev = [wx, wy];

      // ระยะในเฟรมหุ่น (วัดจากตัวเซนเซอร์) แยกตามทิศ
      const ab = Math.atan2(Math.sin(a + yawOffset), Math.cos(a + yawOffset));
      if (r < nearest) { nearest = r; nearestAngle = ab; }
      const deg = (ab * 180) / Math.PI;
      const key = Math.abs(deg) <= 45 ? 'front' : deg > 45 && deg < 135 ? 'left' : deg < -45 && deg > -135 ? 'right' : 'back';
      if (r < sectors[key]) sectors[key] = r;
    }
    pos.needsUpdate = col.needsUpdate = fanPos.needsUpdate = true;
    this.points.geometry.setDrawRange(0, n);
    this.fan.geometry.setDrawRange(0, f * 3);
    this.points.geometry.computeBoundingSphere();

    const fin = (v: number) => (Number.isFinite(v) ? v : null);
    if (Number.isFinite(nearest)) {
      // ตำแหน่งจุดใกล้สุดในเฟรมเซนเซอร์
      const a = nearestAngle - yawOffset;
      const px = nearest * Math.cos(a), py = nearest * Math.sin(a);
      const lp = this.nearestLine.geometry.getAttribute('position') as THREE.BufferAttribute;
      lp.setXYZ(0, 0, 0, 0); lp.setXYZ(1, px, py, 0); lp.needsUpdate = true;
      this.nearestDot.position.set(px, py, 0);
      const col2 = colorFor(nearest, new THREE.Color());
      (this.nearestLine.material as THREE.LineBasicMaterial).color.copy(col2);
      (this.nearestDot.material as THREE.MeshBasicMaterial).color.copy(col2);
      this.label.set(`${nearest.toFixed(2)} m`, `#${col2.getHexString()}`);
      this.label.sprite.position.set(px, py, 0.12);
      this.setNearestVisible(true);
    } else this.setNearestVisible(false);

    const d = (nearestAngle * 180) / Math.PI;
    return {
      nearest: fin(nearest),
      nearestAngle,
      nearestDir: Math.abs(d) <= 45 ? 'หน้า' : d > 45 && d < 135 ? 'ซ้าย' : d < -45 && d > -135 ? 'ขวา' : 'หลัง',
      sectors: { front: fin(sectors.front), left: fin(sectors.left), back: fin(sectors.back), right: fin(sectors.right) },
      points: n,
      hz,
    };
  }

  private setNearestVisible(v: boolean) {
    this.nearestLine.visible = this.nearestDot.visible = this.label.sprite.visible = v;
  }

  /** วงแหวนบอกระยะรอบหุ่น 0.5 / 1 / 2 / 3 m */
  private buildRings() {
    for (const r of [0.5, 1, 2, 3]) {
      const pts: THREE.Vector3[] = [];
      for (let i = 0; i <= 128; i++) {
        const a = (i / 128) * Math.PI * 2;
        pts.push(new THREE.Vector3(r * Math.cos(a), r * Math.sin(a), 0.004));
      }
      const ring = new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts),
        new THREE.LineDashedMaterial({ color: 0x2ee6c8, transparent: true, opacity: r <= 1 ? 0.45 : 0.25, dashSize: 0.06, gapSize: 0.05, depthWrite: false }));
      ring.computeLineDistances();
      this.rings.add(ring);
      const lab = new TextSprite(0.5);
      lab.set(r < 1 ? `${r * 100} cm` : `${r} m`, '#7fe9d6');
      lab.sprite.position.set(r * Math.cos(-Math.PI / 4), r * Math.sin(-Math.PI / 4), 0.03);
      this.rings.add(lab.sprite);
    }
  }
}

/** ป้ายข้อความลอย (canvas texture) */
class TextSprite {
  readonly sprite: THREE.Sprite;
  private canvas = document.createElement('canvas');
  private tex: THREE.CanvasTexture;
  private text = '';
  constructor(scale = 1) {
    this.canvas.width = 256; this.canvas.height = 96;
    this.tex = new THREE.CanvasTexture(this.canvas);
    this.tex.colorSpace = THREE.SRGBColorSpace;
    this.sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: this.tex, transparent: true, depthTest: false, depthWrite: false }));
    this.sprite.scale.set(0.26 * scale, 0.0975 * scale, 1);
    this.sprite.renderOrder = 17;
  }
  set(text: string, color: string) {
    if (text === this.text) return;
    this.text = text;
    const g = this.canvas.getContext('2d')!;
    g.clearRect(0, 0, 256, 96);
    g.fillStyle = 'rgba(6,14,32,0.82)';
    g.strokeStyle = color; g.lineWidth = 4;
    g.beginPath(); g.roundRect(6, 10, 244, 76, 30); g.fill(); g.stroke();
    g.fillStyle = color;
    g.font = '700 44px "Noto Sans Thai", system-ui, sans-serif';
    g.textAlign = 'center'; g.textBaseline = 'middle';
    g.fillText(text, 128, 50);
    this.tex.needsUpdate = true;
  }
}

/** scan จำลองสำหรับโหมด demo: ห้อง 5x4 m + กล่อง 1 ใบ (ray casting ในระนาบ) */
export function demoScan(pose: { x: number; y: number; yaw: number }, sensor = { x: 0.083, y: 0 }): Scan {
  const n = 720, amin = -Math.PI, inc = (2 * Math.PI) / n;
  const walls: Array<[number, number, number, number]> = [
    [-1.5, -2, 3.5, -2], [3.5, -2, 3.5, 2], [3.5, 2, -1.5, 2], [-1.5, 2, -1.5, -2],   // ห้อง
    [1.6, 0.7, 2.1, 0.7], [2.1, 0.7, 2.1, 1.2], [2.1, 1.2, 1.6, 1.2], [1.6, 1.2, 1.6, 0.7],  // กล่อง
    [0.4, -1.3, 0.8, -1.3], [0.8, -1.3, 0.8, -0.9], [0.8, -0.9, 0.4, -0.9], [0.4, -0.9, 0.4, -1.3],
  ];
  const c = Math.cos(pose.yaw), s = Math.sin(pose.yaw);
  const ox = pose.x + sensor.x * c - sensor.y * s, oy = pose.y + sensor.x * s + sensor.y * c;
  const ranges: number[] = [];
  for (let i = 0; i < n; i++) {
    const a = pose.yaw + amin + i * inc, dx = Math.cos(a), dy = Math.sin(a);
    let best = Infinity;
    for (const [x1, y1, x2, y2] of walls) {
      const ex = x2 - x1, ey = y2 - y1, den = dx * ey - dy * ex;
      if (Math.abs(den) < 1e-9) continue;
      const t = ((x1 - ox) * ey - (y1 - oy) * ex) / den, u = ((x1 - ox) * dy - (y1 - oy) * dx) / den;
      if (t > 0 && u >= 0 && u <= 1 && t < best) best = t;
    }
    ranges.push(best + (Math.random() - 0.5) * 0.01);
  }
  return { angle_min: amin, angle_increment: inc, range_min: 0.05, range_max: 12, ranges };
}
