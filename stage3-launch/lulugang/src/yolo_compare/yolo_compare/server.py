#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""yolo_compare: เปรียบเทียบ YOLO11n บน RDK X5 ระหว่าง BPU กับ CPU จากกล้องสด แสดงผลบนเว็บ

  python3 -m yolo_compare.server                     # บน host ของ RDK X5 (python3.10 มี hbm_runtime)
  เปิด http://<IP บอร์ด>:8090

โครงสร้าง:
  Camera   1 thread อ่านภาพล่าสุด (กล้องเดียว ภาพเดียวกันให้ทั้งสอง engine)
  Worker   1 thread ต่อ engine: หยิบภาพใหม่ล่าสุด -> pre / infer / post (จับเวลาแยก) -> สถิติ
  SysMon   1 Hz: CPU รายคอร์, อุณหภูมิ, RAM, BPU
  Bench    รอบวัดผล A/B อัตโนมัติ: BPU อย่างเดียว -> CPU อย่างเดียว -> พร้อมกัน
  HTTP     หน้าเว็บ + /api/* + MJPEG (วาดกรอบเฉพาะตอนมีคนดู ไม่กินเวลาของการวัด)
"""
import argparse
import csv
import io
import json
import os
import socket
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

try:
    import cv2
except ImportError:
    cv2 = None

from .engines import BPU_DEMO, BPU_MODEL, BpuEngine, CpuEngine, match
from .sysmon import SysMon

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'web')
COLORS = {'bpu': (236, 241, 243), 'cpu': (29, 58, 210)}      # BGR: ขาวกระดาษ (A) / แดงชาด (B)
TEXT = {'bpu': (20, 20, 20), 'cpu': (255, 255, 255)}


def default_onnx():
    here = os.path.dirname(os.path.abspath(__file__))
    cands = [os.path.join(here, '..', 'models', 'yolo11n.onnx')]            # รันจากโฟลเดอร์ซอร์ส
    try:                                                                    # ติดตั้งด้วย colcon
        from ament_index_python.packages import get_package_share_directory
        cands.append(os.path.join(get_package_share_directory('yolo_compare'), 'models', 'yolo11n.onnx'))
    except Exception:  # noqa: BLE001
        pass
    cands.append(os.path.expanduser('~/yolo_compare/models/yolo11n.onnx'))
    for p in cands:
        if os.path.isfile(p):
            return os.path.abspath(p)
    return os.path.abspath(os.path.join(here, '..', 'models', 'yolo11n.onnx'))


# ---------------------------------------------------------------- camera

class Camera(threading.Thread):
    """อ่านภาพต่อเนื่อง เก็บแค่ภาพล่าสุด (device = /dev/videoN, ไฟล์วิดีโอ, หรือไฟล์ภาพ สำหรับทดสอบบน PC)"""

    def __init__(self, src, width, height, fps_limit=0.0):
        super().__init__(daemon=True)
        self.src, self.width, self.height = src, width, height
        self.lock = threading.Condition()
        self.frame, self.seq, self.stamp = None, 0, 0.0
        self.error = ''
        self.times = deque(maxlen=60)
        self.still = None
        self.fps_limit = fps_limit
        self.running = True

    def _open(self):
        if os.path.isfile(self.src) and self.src.lower().endswith(('.jpg', '.jpeg', '.png', '.bmp')):
            self.still = cv2.imread(self.src)
            if self.still is None:
                raise RuntimeError(f'อ่านภาพ {self.src} ไม่ได้')
            if not self.fps_limit:
                self.fps_limit = 30.0
            return None
        cap = cv2.VideoCapture(int(self.src) if self.src.isdigit() else self.src,
                               cv2.CAP_V4L2 if self.src.startswith('/dev/') else cv2.CAP_ANY)
        if self.src.startswith('/dev/') or self.src.isdigit():
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        if not cap.isOpened():
            raise RuntimeError(f'เปิดกล้อง {self.src} ไม่ได้ (โปรแกรมอื่นใช้อยู่หรือเปล่า? เช่น yolo_bpu_server.py)')
        return cap

    def run(self):
        cap = None
        while self.running:
            try:
                if cap is None and self.still is None:
                    cap = self._open()
                    self.error = ''
                if self.still is not None:
                    img, ok = self.still.copy(), True
                else:
                    ok, img = cap.read()
                    if not ok and not self.src.startswith('/dev/'):      # วิดีโอจบ -> วนใหม่
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        ok, img = cap.read()
                if not ok:
                    self.error = 'อ่านภาพจากกล้องไม่ได้'
                    time.sleep(0.5)
                    continue
                now = time.time()
                with self.lock:
                    self.frame, self.stamp = img, now
                    self.seq += 1
                    self.times.append(now)
                    self.lock.notify_all()
                if self.fps_limit:
                    time.sleep(max(0.0, 1.0 / self.fps_limit - (time.time() - now)))
            except Exception as e:  # noqa: BLE001
                self.error = str(e)
                cap = None
                time.sleep(2.0)

    def latest(self, after_seq, timeout=1.0):
        with self.lock:
            if self.seq <= after_seq:
                self.lock.wait(timeout)
            return self.frame, self.seq, self.stamp

    def fps(self):
        t = list(self.times)
        return (len(t) - 1) / (t[-1] - t[0]) if len(t) > 2 and t[-1] > t[0] else 0.0

    def info(self):
        f = self.frame
        return {'src': self.src, 'fps': round(self.fps(), 1), 'error': self.error,
                'w': int(f.shape[1]) if f is not None else 0, 'h': int(f.shape[0]) if f is not None else 0}


# ---------------------------------------------------------------- stats

def summarize(vals):
    if not vals:
        return {'mean': None, 'p50': None, 'p95': None, 'min': None, 'max': None}
    a = np.asarray(vals, dtype=np.float64)
    return {'mean': round(float(a.mean()), 2), 'p50': round(float(np.percentile(a, 50)), 2),
            'p95': round(float(np.percentile(a, 95)), 2), 'min': round(float(a.min()), 2),
            'max': round(float(a.max()), 2)}


class EngineStats:
    """เก็บผลล่าสุด N เฟรม: (t, pre, infer, post, total, ndet, thread_cpu_ms)"""

    def __init__(self, n=600):
        self.rows = deque(maxlen=n)
        self.frames = 0
        self.lock = threading.Lock()

    def add(self, row):
        with self.lock:
            self.rows.append(row)
            self.frames += 1

    def reset(self):
        with self.lock:
            self.rows.clear()
            self.frames = 0

    def window(self, since):
        with self.lock:
            return [r for r in self.rows if r[0] >= since]

    def fps(self, span=3.0):
        now = time.time()
        r = self.window(now - span)
        if len(r) < 2:
            return 0.0
        return (len(r) - 1) / max(r[-1][0] - r[0][0], 1e-6)

    def summary(self, since=0.0):
        r = self.window(since)
        cols = list(zip(*r)) if r else [[]] * 7
        return {'n': len(r), 'pre': summarize(cols[1]), 'infer': summarize(cols[2]),
                'post': summarize(cols[3]), 'total': summarize(cols[4]),
                'dets': round(float(np.mean(cols[5])), 2) if r else None,
                'thread_cpu_ms': round(float(np.mean(cols[6])), 2) if r else None}


class Worker(threading.Thread):
    def __init__(self, engine, cam, app):
        super().__init__(daemon=True)
        self.engine, self.cam, self.app = engine, cam, app
        self.enabled = engine.available
        self.stats = EngineStats()
        self.last = (None, [], 0, {})          # frame, dets, seq, timing
        self.last_lock = threading.Lock()
        self.error = engine.error
        self.view_seq = 0

    def run(self):
        seq = 0
        while True:
            if not (self.enabled and self.engine.available):
                time.sleep(0.1)
                continue
            frame, s, stamp = self.cam.latest(seq)
            if frame is None or s == seq:
                continue
            seq = s
            try:
                c0 = time.thread_time()
                dets, pre, inf, post = self.engine.run(frame)
                cpu_ms = (time.thread_time() - c0) * 1e3
            except Exception as e:  # noqa: BLE001
                self.error = f'{type(e).__name__}: {e}'
                time.sleep(1.0)
                continue
            self.error = ''
            now = time.time()
            total = pre + inf + post
            self.stats.add((now, pre, inf, post, total, len(dets), cpu_ms))
            with self.last_lock:
                self.last = (frame, dets, s, {'pre': pre, 'infer': inf, 'post': post, 'total': total})
            self.app.on_result(self.engine.key, s, dets)


# ---------------------------------------------------------------- app

class App:
    def __init__(self, a):
        self.a = a
        self.cam = Camera(a.source, a.width, a.height)
        self.sysmon = SysMon()
        self.sys = self.sysmon.sample()
        bpu = BpuEngine(a.bpu_model, a.conf, a.nms, a.bpu_demo) if not a.no_bpu else None
        cpu = CpuEngine(a.onnx, a.conf, a.nms, a.cpu_threads, backend=a.cpu_backend) if not a.no_cpu else None
        self.workers = {}
        for e in (bpu, cpu):
            if e is not None:
                self.workers[e.key] = Worker(e, self.cam, self)
        self.results = {k: deque(maxlen=60) for k in self.workers}   # (seq, dets) สำหรับเทียบผล
        self.agree = deque(maxlen=300)                                 # (t, matched, only_bpu, only_cpu, mean_iou)
        self.res_lock = threading.Lock()
        self.history = deque(maxlen=a.history)
        self.bench = {'state': 'idle', 'phase': '', 'progress': 0.0, 'results': [], 'started': None}
        self.started = time.time()

    # -- ผลตรวจจับของเฟรมเดียวกันจากสอง engine -> วัดความตรงกัน
    def on_result(self, key, seq, dets):
        if len(self.workers) < 2:
            return
        other = 'cpu' if key == 'bpu' else 'bpu'
        with self.res_lock:
            self.results[key].append((seq, dets))
            for s, od in self.results[other]:
                if s == seq:
                    b, c = (dets, od) if key == 'bpu' else (od, dets)
                    pairs, ob, oc = match(b, c, self.a.match_iou)
                    miou = float(np.mean([p[2] for p in pairs])) if pairs else None
                    self.agree.append((time.time(), len(pairs), ob, oc, miou))
                    break

    def agree_summary(self, since=0.0):
        rows = [r for r in list(self.agree) if r[0] >= since]
        if not rows:
            return {'frames': 0}
        m = sum(r[1] for r in rows)
        ob = sum(r[2] for r in rows)
        oc = sum(r[3] for r in rows)
        ious = [r[4] for r in rows if r[4] is not None]
        tot = m + ob + oc
        return {'frames': len(rows), 'matched': m, 'only_bpu': ob, 'only_cpu': oc,
                'agree_pct': round(100.0 * m / tot, 1) if tot else 100.0,
                'mean_iou': round(float(np.mean(ious)), 3) if ious else None}

    def start(self):
        self.cam.start()
        for w in self.workers.values():
            w.start()
        threading.Thread(target=self._tick, daemon=True).start()

    def _tick(self):
        while True:
            time.sleep(1.0)
            self.sys = self.sysmon.sample()
            now = time.time()
            row = {'t': round(now, 2), 'cpu': self.sys['cpu'], 'proc_cpu': self.sys['proc_cpu'],
                   'temp': self.sys['temp_max'], 'bpu_load': self.sys['bpu'], 'cam_fps': round(self.cam.fps(), 1)}
            for k, w in self.workers.items():
                r = w.stats.window(now - 1.0)
                row[k + '_fps'] = round(w.stats.fps(2.0), 2) if w.enabled else 0
                row[k + '_ms'] = round(float(np.mean([x[4] for x in r])), 1) if r else None
                row[k + '_infer'] = round(float(np.mean([x[2] for x in r])), 1) if r else None
            self.history.append(row)

    # -- รอบวัดผล A/B: แต่ละช่วงเปิดเฉพาะ engine ที่กำหนด (ช่วงอุ่นเครื่องไม่นับ)
    def run_bench(self, seconds, warmup):
        if self.bench['state'] == 'running':
            return False
        keys = [k for k, w in self.workers.items() if w.engine.available]
        phases = [(k.upper() + ' อย่างเดียว', [k]) for k in keys]
        if len(keys) == 2:
            phases.append(('BPU + CPU พร้อมกัน', keys))
        self.bench = {'state': 'running', 'phase': '', 'progress': 0.0, 'results': [],
                      'started': time.time(), 'seconds': seconds, 'warmup': warmup}
        threading.Thread(target=self._bench, args=(phases, seconds, warmup), daemon=True).start()
        return True

    def _bench(self, phases, seconds, warmup):
        saved = {k: w.enabled for k, w in self.workers.items()}
        total = len(phases) * (seconds + warmup)
        done = 0.0
        try:
            for name, on in phases:
                self.bench['phase'] = name
                for k, w in self.workers.items():
                    w.enabled = k in on
                t_end_warm = time.time() + warmup
                while time.time() < t_end_warm:
                    time.sleep(0.2)
                    self.bench['progress'] = (done + warmup - (t_end_warm - time.time())) / total
                done += warmup
                t0 = time.time()
                sys_rows = []
                while time.time() - t0 < seconds:
                    time.sleep(1.0)
                    sys_rows.append(self.sys)
                    self.bench['progress'] = (done + time.time() - t0) / total
                done += seconds
                res = {'phase': name, 'engines': on, 'seconds': seconds}
                for k in on:
                    st = self.workers[k].stats
                    s = st.summary(t0)
                    s['fps'] = round(s['n'] / seconds, 2)
                    res[k] = s
                res['sys'] = {
                    'cpu': round(float(np.mean([r['cpu'] for r in sys_rows])), 1) if sys_rows else None,
                    'proc_cpu': round(float(np.mean([r['proc_cpu'] for r in sys_rows])), 1) if sys_rows else None,
                    'temp_max': max([r['temp_max'] for r in sys_rows if r['temp_max'] is not None], default=None),
                    'bpu': round(float(np.mean([r['bpu'] for r in sys_rows if r['bpu'] is not None])), 1)
                    if any(r['bpu'] is not None for r in sys_rows) else None,
                    'rss_mb': sys_rows[-1]['rss_mb'] if sys_rows else None,
                }
                if len(on) == 2:
                    res['agree'] = self.agree_summary(t0)
                self.bench['results'].append(res)
            self.bench['state'] = 'done'
        except Exception as e:  # noqa: BLE001
            self.bench['state'] = 'error'
            self.bench['phase'] = str(e)
        finally:
            for k, w in self.workers.items():
                w.enabled = saved[k] and w.engine.available
            self.bench['progress'] = 1.0

    def stats(self):
        now = time.time()
        eng = {}
        for k, w in self.workers.items():
            e = w.engine
            s = w.stats.summary(now - self.a.window)
            s.update({'key': k, 'label': e.label, 'available': e.available, 'backend': e.backend,
                      'enabled': w.enabled, 'error': w.error or e.error, 'fps': round(w.stats.fps(), 2),
                      'frames': w.stats.frames})
            eng[k] = s
        return {'engines': eng, 'agree': self.agree_summary(now - self.a.window), 'sys': self.sys,
                'cam': self.cam.info(), 'bench': self.bench, 'window': self.a.window,
                'conf': self.a.conf, 'nms': self.a.nms, 'host': socket.gethostname(),
                'uptime': round(now - self.started)}

    def control(self, req):
        act = req.get('action')
        if act == 'enable':
            w = self.workers.get(req.get('engine'))
            if w is None:
                return {'ok': False, 'error': 'ไม่มี engine นี้'}
            if self.bench['state'] == 'running':
                return {'ok': False, 'error': 'กำลังวัดผลอยู่'}
            w.enabled = bool(req.get('enabled')) and w.engine.available
            return {'ok': True}
        if act == 'reset':
            for w in self.workers.values():
                w.stats.reset()
            self.agree.clear()
            self.history.clear()
            return {'ok': True}
        if act == 'bench':
            ok = self.run_bench(float(req.get('seconds', self.a.bench_seconds)),
                                float(req.get('warmup', self.a.bench_warmup)))
            return {'ok': ok, 'error': '' if ok else 'กำลังวัดผลอยู่'}
        return {'ok': False, 'error': f'ไม่รู้จัก action {act!r}'}

    def history_csv(self):
        rows = list(self.history)
        buf = io.StringIO()
        if rows:
            keys = sorted({k for r in rows for k in r}, key=lambda k: (k != 't', k))
            wr = csv.DictWriter(buf, fieldnames=keys)
            wr.writeheader()
            wr.writerows(rows)
        return buf.getvalue()

    def bench_csv(self):
        buf = io.StringIO()
        wr = csv.writer(buf)
        wr.writerow(['phase', 'engine', 'fps', 'total_mean_ms', 'total_p50_ms', 'total_p95_ms',
                     'pre_mean_ms', 'infer_mean_ms', 'post_mean_ms', 'thread_cpu_ms', 'dets_per_frame',
                     'sys_cpu_pct', 'proc_cpu_pct_of_1core', 'temp_max_c', 'bpu_load', 'agree_pct', 'mean_iou'])
        for r in self.bench['results']:
            for k in r['engines']:
                s = r[k]
                ag = r.get('agree', {})
                wr.writerow([r['phase'], k, s['fps'], s['total']['mean'], s['total']['p50'], s['total']['p95'],
                             s['pre']['mean'], s['infer']['mean'], s['post']['mean'], s['thread_cpu_ms'],
                             s['dets'], r['sys']['cpu'], r['sys']['proc_cpu'], r['sys']['temp_max'],
                             r['sys']['bpu'], ag.get('agree_pct', ''), ag.get('mean_iou', '')])
        return buf.getvalue()

    def render(self, key, width):
        w = self.workers[key]
        with w.last_lock:
            frame, dets, seq, tm = w.last
        if frame is None:
            frame = self.cam.frame
            if frame is None:
                return None, 0
            dets, tm = [], {}
        img = frame.copy()
        col = COLORS.get(key, (0, 255, 0))
        for d in dets:
            x1, y1, x2, y2 = [int(v) for v in d['box']]
            cv2.rectangle(img, (x1, y1), (x2, y2), col, 2)
            lab = f"{d['name']} {d['conf']:.2f}"
            (tw, th), _ = cv2.getTextSize(lab, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
            cv2.rectangle(img, (x1, max(0, y1 - th - 6)), (x1 + tw + 4, y1), col, -1)
            cv2.putText(img, lab, (x1 + 2, y1 - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.5, TEXT.get(key, (255, 255, 255)), 1,
                        cv2.LINE_AA)
        if img.shape[1] > width:
            img = cv2.resize(img, (width, int(img.shape[0] * width / img.shape[1])), interpolation=cv2.INTER_AREA)
        ok, jpg = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, self.a.jpeg_quality])
        return (jpg.tobytes() if ok else None), seq


# ---------------------------------------------------------------- HTTP

def make_handler(app):
    class H(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype='application/json; charset=utf-8', extra=None):
            if isinstance(body, str):
                body = body.encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, ensure_ascii=False))

        def do_GET(self):
            path = self.path.split('?', 1)[0]
            if path in ('/', '/index.html'):
                return self._static('index.html', 'text/html; charset=utf-8')
            if path in ('/app.js', '/style.css'):
                return self._static(path[1:], 'text/javascript; charset=utf-8' if path.endswith('.js')
                                    else 'text/css; charset=utf-8')
            if path == '/api/stats':
                return self._json(app.stats())
            if path == '/api/history':
                return self._json(list(app.history))
            if path == '/api/history.csv':
                return self._send(200, app.history_csv(), 'text/csv; charset=utf-8',
                                  {'Content-Disposition': 'attachment; filename="yolo_compare_history.csv"'})
            if path == '/api/bench.csv':
                return self._send(200, app.bench_csv(), 'text/csv; charset=utf-8',
                                  {'Content-Disposition': 'attachment; filename="yolo_compare_bench.csv"'})
            if path == '/api/report.json':
                rep = {'stats': app.stats(), 'history': list(app.history), 'bench': app.bench}
                return self._send(200, json.dumps(rep, ensure_ascii=False, indent=1), 'application/json',
                                  {'Content-Disposition': 'attachment; filename="yolo_compare_report.json"'})
            if path.startswith('/stream/') and path.endswith('.mjpg'):
                return self._mjpeg(path[len('/stream/'):-len('.mjpg')])
            if path.startswith('/snap/') and path.endswith('.jpg'):
                key = path[len('/snap/'):-len('.jpg')]
                if key in app.workers:
                    jpg, _ = app.render(key, app.a.stream_width)
                    if jpg:
                        return self._send(200, jpg, 'image/jpeg')
            return self._send(404, 'not found', 'text/plain')

        def do_POST(self):
            if self.path.split('?', 1)[0] != '/api/control':
                return self._send(404, 'not found', 'text/plain')
            n = int(self.headers.get('Content-Length') or 0)
            try:
                req = json.loads(self.rfile.read(n) or b'{}')
            except ValueError:
                return self._json({'ok': False, 'error': 'JSON ไม่ถูกต้อง'}, 400)
            return self._json(app.control(req))

        def _static(self, name, ctype):
            p = os.path.join(WEB, name)
            try:
                with open(p, 'rb') as f:
                    return self._send(200, f.read(), ctype)
            except OSError:
                return self._send(404, 'not found', 'text/plain')

        def _mjpeg(self, key):
            if key not in app.workers:
                return self._send(404, 'not found', 'text/plain')
            self.close_connection = True
            self.send_response(200)
            self.send_header('Content-Type', 'multipart/x-mixed-replace; boundary=frame')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Connection', 'close')
            self.end_headers()
            dt = 1.0 / max(app.a.stream_fps, 0.5)
            last = -1
            try:
                while True:
                    t0 = time.time()
                    w = app.workers[key]
                    seq = w.last[2] if w.enabled else app.cam.seq
                    if seq != last:
                        jpg, last = app.render(key, app.a.stream_width)
                        if jpg:
                            self.wfile.write(b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: '
                                             + str(len(jpg)).encode() + b'\r\n\r\n' + jpg + b'\r\n')
                    time.sleep(max(0.02, dt - (time.time() - t0)))
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

    return H


def lan_ips():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('8.8.8.8', 80))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return sorted(ips) or ['127.0.0.1']


def main(argv=None):
    p = argparse.ArgumentParser(description='YOLO11n BPU vs CPU บน RDK X5 (หน้าเว็บ)')
    p.add_argument('--source', default='/dev/video0', help='กล้อง /dev/videoN, ไฟล์วิดีโอ หรือไฟล์ภาพ (ทดสอบ)')
    p.add_argument('--width', type=int, default=640)
    p.add_argument('--height', type=int, default=480)
    p.add_argument('--port', type=int, default=8090)
    p.add_argument('--host', default='0.0.0.0')
    p.add_argument('--conf', type=float, default=0.4, help='เกณฑ์ความมั่นใจ (เท่ากันทั้งสองฝั่ง)')
    p.add_argument('--nms', type=float, default=0.45)
    p.add_argument('--onnx', default=default_onnx(), help='yolo11n.onnx สำหรับฝั่ง CPU')
    p.add_argument('--cpu-threads', type=int, default=0, help='0 = ทุกคอร์')
    p.add_argument('--cpu-backend', default='auto', choices=['auto', 'onnxruntime', 'opencv'])
    p.add_argument('--bpu-model', default=BPU_MODEL)
    p.add_argument('--bpu-demo', default=BPU_DEMO)
    p.add_argument('--no-bpu', action='store_true')
    p.add_argument('--no-cpu', action='store_true')
    p.add_argument('--window', type=float, default=10.0, help='วินาทีที่ใช้คิดสถิติสด')
    p.add_argument('--history', type=int, default=600, help='จำนวนวินาทีของกราฟย้อนหลัง')
    p.add_argument('--match-iou', type=float, default=0.5)
    p.add_argument('--bench-seconds', type=float, default=20.0)
    p.add_argument('--bench-warmup', type=float, default=3.0)
    p.add_argument('--stream-fps', type=float, default=8.0)
    p.add_argument('--stream-width', type=int, default=480)
    p.add_argument('--jpeg-quality', type=int, default=65)
    a = p.parse_args(argv)
    if cv2 is None:
        raise SystemExit('ต้องมี OpenCV (python3-opencv)')

    app = App(a)
    for k, w in app.workers.items():
        e = w.engine
        print(f'[yolo_compare] {e.label}: ' + (e.backend if e.available else f'ใช้ไม่ได้ — {e.error}'), flush=True)
    app.start()
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(app))
    srv.daemon_threads = True
    for ip in lan_ips():
        print(f'[yolo_compare] เปิดเว็บ: http://{ip}:{a.port}', flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == '__main__':
    main()
