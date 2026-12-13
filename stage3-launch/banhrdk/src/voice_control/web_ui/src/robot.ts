// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Apiluck Noppkun
// โมเดลหุ่น: URDF จริง (urdf-loader) หรือ fallback โมเดลแมคคานัมที่สร้างเอง
import * as THREE from 'three';
import URDFLoader, { type URDFRobot } from 'urdf-loader';
import { ColladaLoader } from 'three/examples/jsm/loaders/ColladaLoader.js';
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { OBJLoader } from 'three/examples/jsm/loaders/OBJLoader.js';
import { WHEELS, type WheelName } from './kinematics';

export interface RobotModel {
  object: THREE.Object3D;
  source: 'urdf' | 'fallback';
  setWheelAngles(a: Partial<Record<WheelName, number>>): void;
}

/** package://pkg/path -> /pkg/pkg/path, file:///abs -> /file/abs (เสิร์ฟโดย web_server) */
export function meshUrl(url: string): string {
  if (url.startsWith('package://')) return '/pkg/' + url.slice('package://'.length);
  if (url.startsWith('file://')) return '/file' + url.slice('file://'.length);
  return url;
}

export interface UrdfStats {
  chars: number;
  links: number;
  joints: number;
  wheelJoints: string[];
  meshTotal: number;
  meshOk: number;
  meshFailed: string[];
  bboxSize: [number, number, number];
  scaleApplied: number;
  visibleMeshes: number;
}

const LOG = (...a: unknown[]) => console.log('[URDF]', ...a);

export function loadUrdf(xml: string, timeoutMs = 30000): Promise<{ model: RobotModel; stats: UrdfStats }> {
  return new Promise((resolve, reject) => {
    const stats: UrdfStats = {
      chars: xml.length, links: 0, joints: 0, wheelJoints: [], meshTotal: 0, meshOk: 0, meshFailed: [],
      bboxSize: [0, 0, 0], scaleApplied: 1, visibleMeshes: 0,
    };
    LOG(`ได้ URDF ${xml.length} ตัวอักษร`);
    const loader = new URDFLoader();
    loader.packages = (pkg: string) => `/pkg/${pkg}`;
    let outstanding = 0;
    let parsed = false;
    let robot: URDFRobot;
    loader.loadMeshCb = (path, _mgr, done) => {
      const url = meshUrl(path);
      const ext = url.split('?')[0].split('.').pop()?.toLowerCase();
      const t0 = performance.now();
      stats.meshTotal++;
      outstanding++;
      LOG(`โหลด mesh: ${path} -> ${url}`);
      const ok = (obj: THREE.Object3D) => {
        stats.meshOk++;
        let tris = 0;
        obj.traverse((o) => {
          const g = (o as THREE.Mesh).geometry as THREE.BufferGeometry | undefined;
          if (g) tris += (g.index ? g.index.count : g.getAttribute('position')?.count ?? 0) / 3;
        });
        LOG(`  ✓ ${url} (${Math.round(performance.now() - t0)} ms, ${Math.round(tris)} สามเหลี่ยม)`);
        done(obj);
        settle();
      };
      const fail = (e: unknown) => {
        stats.meshFailed.push(url);
        console.warn('[URDF]   ✗ โหลด mesh ไม่ได้', url, e);
        done(new THREE.Object3D(), e as Error);
        settle();
      };
      // ใช้ manager แยกต่อไฟล์ (ไม่พึ่ง LoadingManager ของ urdf-loader ซึ่งตอน parse() ไม่ได้นับ mesh)
      const mgr = new THREE.LoadingManager();
      if (ext === 'dae') new ColladaLoader(mgr).load(url, (c) => ok(c.scene), undefined, fail);
      else if (ext === 'stl') new STLLoader(mgr).load(url, (g) => ok(new THREE.Mesh(g, new THREE.MeshStandardMaterial({ color: 0x9aa6b8 }))), undefined, fail);
      else if (ext === 'glb' || ext === 'gltf') new GLTFLoader(mgr).load(url, (g) => ok(g.scene), undefined, fail);
      else if (ext === 'obj') new OBJLoader(mgr).load(url, (o) => ok(o), undefined, fail);
      else fail(new Error(`ชนิดไฟล์ .${ext} ไม่รองรับ`));
    };

    const timer = window.setTimeout(() => {
      if (outstanding > 0) {
        console.warn(`[URDF] mesh ยังโหลดไม่เสร็จ ${outstanding} ไฟล์หลัง ${timeoutMs / 1000} s -> ใช้เท่าที่ได้`);
        outstanding = 0;
        finish();
      }
    }, timeoutMs);

    function settle() {
      outstanding--;
      if (parsed && outstanding === 0) finish();
    }

    let finished = false;
    function finish() {
      if (finished) return;
      finished = true;
      window.clearTimeout(timer);
      robot.traverse((o) => {
        const m = o as THREE.Mesh;
        if (!m.isMesh) return;
        m.castShadow = true;
        m.receiveShadow = true;
        // วัสดุจาก URDF เป็น Phong -> เปลี่ยนเป็น Standard ให้เข้ากับแสง PBR
        const old = m.material as THREE.MeshPhongMaterial;
        if (old && (old as THREE.Material).type === 'MeshPhongMaterial') {
          m.material = new THREE.MeshStandardMaterial({
            color: old.color, roughness: 0.55, metalness: 0.15,
            transparent: old.transparent && old.opacity < 1, opacity: old.opacity, side: THREE.DoubleSide,
          });
        }
        stats.visibleMeshes++;
      });

      // กล่องขอบเขต (ในเฟรมของหุ่นเอง)
      robot.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(robot);
      if (box.isEmpty()) {
        LOG('กล่องขอบเขตว่าง (ไม่มี geometry ที่มองเห็นได้)');
      } else {
        const size = box.getSize(new THREE.Vector3());
        // mesh หน่วย mm โดยไม่มี scale ใน URDF -> หุ่นยาวหลายร้อยเมตร
        const maxDim = Math.max(size.x, size.y, size.z);
        if (maxDim > 20) {
          stats.scaleApplied = 0.001;
          robot.scale.setScalar(0.001);
          console.warn(`[URDF] ขนาด ${maxDim.toFixed(1)} m ใหญ่ผิดปกติ -> น่าจะเป็นหน่วย mm, ย่อ 0.001`);
          robot.updateMatrixWorld(true);
          box.setFromObject(robot);
          box.getSize(size);
        }
        stats.bboxSize = [size.x, size.y, size.z];
        LOG(`ขนาดหุ่น ${size.x.toFixed(3)} x ${size.y.toFixed(3)} x ${size.z.toFixed(3)} m, ` +
            `min z = ${box.min.z.toFixed(3)} m`);
        // วางล้อให้แตะพื้น (เฉพาะเมื่อกล่องมีค่าจริง; กล่องว่างให้ค่า Infinity -> หุ่นหายไป)
        if (Number.isFinite(box.min.z) && Math.abs(box.min.z) > 0.002 && Math.abs(box.min.z) < 1) {
          robot.position.z -= box.min.z;
          LOG(`ยกหุ่น ${(-box.min.z).toFixed(3)} m ให้ล้อแตะพื้น`);
        }
      }
      const joints = findWheelJoints(robot);
      stats.wheelJoints = Object.keys(joints);
      LOG(`เสร็จ: link ${stats.links}, joint ${stats.joints}, mesh สำเร็จ ${stats.meshOk}/${stats.meshTotal}` +
          `${stats.meshFailed.length ? `, ล้มเหลว ${stats.meshFailed.length}: ${stats.meshFailed.join(', ')}` : ''}, ` +
          `ล้อที่พบ: ${stats.wheelJoints.join(', ') || '-'}`);
      resolve({
        stats,
        model: {
          object: robot,
          source: 'urdf',
          setWheelAngles(a) {
            for (const n of WHEELS) {
              const v = a[n];
              if (v !== undefined && Number.isFinite(v) && joints[n]) joints[n]!.setJointValue(v);
            }
          },
        },
      });
    }

    try {
      robot = loader.parse(xml);
    } catch (e) {
      window.clearTimeout(timer);
      reject(e);
      return;
    }
    stats.links = Object.keys(robot?.links ?? {}).length;
    stats.joints = Object.keys(robot?.joints ?? {}).length;
    LOG(`parse แล้ว: ชื่อ "${robot?.robotName ?? '?'}", link ${stats.links}, joint ${stats.joints}, mesh ${stats.meshTotal} ไฟล์`);
    if (!stats.links) {
      window.clearTimeout(timer);
      reject(new Error('URDF ไม่มี link'));
      return;
    }
    parsed = true;
    if (outstanding === 0) finish();
  });
}

function findWheelJoints(robot: URDFRobot) {
  const out: Partial<Record<WheelName, { setJointValue(v: number): void }>> = {};
  for (const [name, j] of Object.entries(robot.joints ?? {})) {
    if (j.jointType !== 'continuous' && j.jointType !== 'revolute') continue;
    const n = name.toLowerCase();
    if (!n.includes('wheel')) continue;
    const fb = /front|^f[lr]_|_f[lr]_/.test(n) ? 'front' : /rear|back|^[rb][lr]_|_[rb][lr]_/.test(n) ? 'rear' : '';
    const lr = /left|^[fbr]l_|_[fbr]l_/.test(n) ? 'left' : /right|^[fbr]r_|_[fbr]r_/.test(n) ? 'right' : '';
    const key = `${fb}_${lr}`;
    if ((WHEELS as readonly string[]).includes(key)) out[key as WheelName] = j as unknown as { setJointValue(v: number): void };
  }
  return out;
}

/** โมเดลแมคคานัมสร้างเอง (ขนาดตาม URDF ของ LUNA: ตัวถัง 0.4x0.3x0.15, ล้อ r0.05 ที่ ±0.2) */
export function buildFallbackRobot(): RobotModel {
  const root = new THREE.Group();
  const r = 0.05, w = 0.05, lx = 0.2, ly = 0.2, baseZ = r + 0.045;

  const bodyMat = new THREE.MeshStandardMaterial({ color: 0xe9eef5, roughness: 0.45, metalness: 0.1 });
  const darkMat = new THREE.MeshStandardMaterial({ color: 0x1b2436, roughness: 0.6, metalness: 0.3 });
  const accent = new THREE.MeshStandardMaterial({ color: 0x2ee6c8, emissive: 0x2ee6c8, emissiveIntensity: 0.9 });

  const body = new THREE.Mesh(roundedBox(0.4, 0.3, 0.12, 0.025), bodyMat);
  body.position.z = baseZ;
  const deck = new THREE.Mesh(new THREE.BoxGeometry(0.34, 0.24, 0.02), darkMat);
  deck.position.z = baseZ + 0.07;
  const strip = new THREE.Mesh(new THREE.BoxGeometry(0.005, 0.22, 0.012), accent);   // ไฟหน้า
  strip.position.set(0.2 + 0.002, 0, baseZ + 0.02);
  const lidar = new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.035, 0.04, 32), darkMat);
  lidar.rotation.x = Math.PI / 2;
  lidar.position.set(0.0475, 0, baseZ + 0.1);
  root.add(body, deck, strip, lidar);

  const wheels: Partial<Record<WheelName, THREE.Object3D>> = {};
  const pos: Record<WheelName, [number, number]> = {
    front_left: [lx, ly], front_right: [lx, -ly], rear_left: [-lx, ly], rear_right: [-lx, -ly],
  };
  for (const n of WHEELS) {
    const [x, y] = pos[n];
    const mount = new THREE.Group();
    mount.position.set(x, y, r);
    const spin = new THREE.Group();          // หมุนรอบแกน y (เหมือน joint ใน URDF)
    // ลูกกลิ้งเฉียง 45°: FL/RR ทิศหนึ่ง, FR/RL อีกทิศ (X-configuration)
    const sign = n === 'front_left' || n === 'rear_right' ? 1 : -1;
    spin.add(mecanumWheel(r, w, sign));
    mount.add(spin);
    root.add(mount);
    wheels[n] = spin;
  }
  root.traverse((o) => { const m = o as THREE.Mesh; if (m.isMesh) { m.castShadow = true; m.receiveShadow = true; } });
  return {
    object: root,
    source: 'fallback',
    setWheelAngles(a) {
      for (const n of WHEELS) if (a[n] !== undefined && wheels[n]) wheels[n]!.rotation.y = a[n]!;
    },
  };
}

function mecanumWheel(r: number, w: number, sign: number): THREE.Object3D {
  const g = new THREE.Group();
  const hubMat = new THREE.MeshStandardMaterial({ color: 0x8a96a8, roughness: 0.35, metalness: 0.75 });
  const rollerMat = new THREE.MeshStandardMaterial({ color: 0x20262f, roughness: 0.8 });
  // แผ่นข้าง 2 แผ่น (แกนล้อ = y)
  for (const s of [-1, 1]) {
    const plate = new THREE.Mesh(new THREE.CylinderGeometry(r * 0.72, r * 0.72, 0.006, 28), hubMat);
    plate.position.y = (s * w) / 2;
    g.add(plate);
  }
  const hub = new THREE.Mesh(new THREE.CylinderGeometry(r * 0.3, r * 0.3, w * 1.05, 20), hubMat);
  g.add(hub);
  const n = 10;
  const rollerLen = w * 1.2;
  for (let i = 0; i < n; i++) {
    const a = (i / n) * Math.PI * 2;
    const roller = new THREE.Mesh(new THREE.CapsuleGeometry(r * 0.16, rollerLen * 0.75, 4, 10), rollerMat);
    const holder = new THREE.Group();
    holder.rotation.y = a;                         // รอบแกนล้อ
    roller.position.x = r * 0.84;
    roller.rotation.x = sign * Math.PI / 4;        // เอียง 45° จากแกนล้อ
    holder.add(roller);
    g.add(holder);
  }
  return g;
}

function roundedBox(x: number, y: number, z: number, rad: number): THREE.BufferGeometry {
  const shape = new THREE.Shape();
  const hx = x / 2 - rad, hy = y / 2 - rad;
  shape.absarc(hx, hy, rad, 0, Math.PI / 2, false);
  shape.absarc(-hx, hy, rad, Math.PI / 2, Math.PI, false);
  shape.absarc(-hx, -hy, rad, Math.PI, Math.PI * 1.5, false);
  shape.absarc(hx, -hy, rad, Math.PI * 1.5, Math.PI * 2, false);
  const geo = new THREE.ExtrudeGeometry(shape, { depth: z, bevelEnabled: true, bevelSize: 0.006, bevelThickness: 0.006, bevelSegments: 3 });
  geo.translate(0, 0, -z / 2);
  return geo;
}
