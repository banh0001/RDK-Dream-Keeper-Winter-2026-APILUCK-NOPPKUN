# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""web_server: เสิร์ฟหน้าเว็บมือถือผ่าน HTTPS + WebSocket (aiohttp)

มือถือ -> PC  (WebSocket /ws)
  binary frame          : PCM int16 little-endian, 16 kHz mono (ระหว่างกดค้าง)
  {"type":"start"}      : เริ่มพูด (ล้าง buffer)
  {"type":"end"}        : ปล่อยปุ่ม -> publish /voice/audio
  {"type":"cancel"}     : ทิ้งเสียงที่อัด
  {"type":"stop"}       : ปุ่ม STOP -> publish /voice/stop ทันที (ไม่ผ่าน ASR/LLM)
  {"type":"text","text":"..."} : ปุ่มลัด/พิมพ์ -> publish /voice/text (ข้าม ASR)

PC -> มือถือ  {"type": "hello|audio|asr|tts|text|intent|reply|status", ...}
              binary frame = WAV ของเสียงตอบ (จาก tts_node)
"""
import asyncio
import json
import os
import socket
import ssl
import subprocess
import threading
import time
import wave
from array import array

import numpy as np

import rclpy
from aiohttp import WSMsgType, web
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import Empty, Int16MultiArray, String, UInt8MultiArray

from . import i18n
from .config_utils import package_share


def audio_stats(pcm):
    """ระดับเสียงของประโยคที่อัด: peak/rms เป็น dBFS, สัดส่วนที่ clip, และคำแนะนำ (ว่าง = ปกติ)"""
    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    if x.size == 0:
        return {'peak_db': -120.0, 'rms_db': -120.0, 'clip': 0.0, 'advice': ''}
    peak = float(np.max(np.abs(x)))
    # rms ของช่วงที่ดังที่สุด (เฟรม 30 ms) = ระดับเสียงพูด ไม่ถูกช่วงเงียบดึงลง
    n = 480
    frames = x[: x.size // n * n].reshape(-1, n) if x.size >= n else x.reshape(1, -1)
    frame_rms = np.sqrt(np.mean(frames ** 2, axis=1))
    speech = float(np.percentile(frame_rms, 90))
    clip = float(np.mean(np.abs(x) > 0.985))
    db = lambda v: round(20 * np.log10(max(v, 1e-6)), 1)  # noqa: E731
    st = {'peak_db': db(peak), 'rms_db': db(speech), 'clip': round(clip, 4)}
    if clip > 0.002:
        st['advice'] = 'เสียงแตก (ดังเกิน) — ถือมือถือห่างปากขึ้นอีกนิด ไม่ต้องตะโกน'
    elif st['rms_db'] < -40:
        st['advice'] = 'เสียงเบามาก — พูดใกล้ไมค์ (ด้านล่างของมือถือ) และอย่าเอานิ้วปิดรูไมค์'
    else:
        st['advice'] = ''
    return st


MESH_EXTS = {'.dae', '.stl', '.obj', '.mtl', '.glb', '.gltf', '.bin', '.png', '.jpg', '.jpeg'}


def local_ips():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('8.8.8.8', 80))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        out = subprocess.run(['hostname', '-I'], capture_output=True, text=True, timeout=2).stdout
        ips.update(ip for ip in out.split() if ':' not in ip)
    except (OSError, subprocess.SubprocessError):
        pass
    return sorted(ips) or ['127.0.0.1']


def _cert_info(cert):
    """คืน (subject, SAN) ของ cert หรือ ('', '') ถ้าอ่านไม่ได้"""
    try:
        out = subprocess.run(['openssl', 'x509', '-in', cert, '-noout', '-subject',
                              '-ext', 'subjectAltName'],
                             capture_output=True, text=True, timeout=5).stdout
        return out, out
    except (OSError, subprocess.SubprocessError):
        return '', ''


def ensure_self_signed_cert(cert, key, logger):
    """สร้าง cert self-signed ด้วย openssl ถ้ายังไม่มี หรือ IP ของเครื่องเปลี่ยน (ย้าย WiFi/ฮอตสปอต)

    จะสร้างใหม่เฉพาะ cert ที่ระบบนี้สร้างเอง (CN=voice-control) ไม่แตะ cert จาก mkcert
    """
    if os.path.exists(cert) and os.path.exists(key):
        subject, san = _cert_info(cert)
        if 'voice-control' not in subject:
            return                                   # cert ของผู้ใช้เอง (เช่น mkcert)
        missing = [ip for ip in local_ips() if f'IP Address:{ip}' not in san]
        if not missing:
            return
        logger.warn(f'IP ของเครื่องเปลี่ยน ({", ".join(missing)} ไม่อยู่ใน cert) -> สร้าง cert ใหม่')
    os.makedirs(os.path.dirname(cert), exist_ok=True)
    san = ','.join(['DNS:localhost'] + [f'IP:{ip}' for ip in local_ips() + ['127.0.0.1']])
    cmd = ['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-sha256',
           '-days', '825', '-keyout', key, '-out', cert,
           '-subj', '/CN=voice-control', '-addext', f'subjectAltName={san}']
    logger.info(f'สร้าง self-signed cert: {cert}')
    subprocess.run(cmd, check=True, capture_output=True)
    os.chmod(key, 0o600)


class CameraRelay:
    """รับภาพ JPEG จาก <camera_topic>/compressed แล้วส่งเป็น MJPEG ให้เบราว์เซอร์ (<img src="/camera.mjpg">)

    subscribe เฉพาะตอนมีคนดู: ไม่มีคนดู = กล้อง/image_transport ไม่ต้องบีบอัด JPEG ให้เสียแรง CPU
    """
    BOUNDARY = 'lunaframe'

    def __init__(self, node):
        self.node = node
        self.topic = node.get_parameter('camera_topic').value.rstrip('/') + '/compressed'
        self.max_fps = float(node.get_parameter('camera_max_fps').value)
        self.sub = None
        self.viewers = 0
        self.lock = threading.Lock()
        self.frame = None          # bytes JPEG ล่าสุด
        self.frame_t = 0.0
        self.frame_id = 0
        self.format = ''
        self.fps = 0.0
        self._fps_n, self._fps_t0 = 0, time.monotonic()

    # ---- ROS ----
    def _on_image(self, msg):
        fmt = (msg.format or '').lower()
        if 'jpeg' not in fmt and 'jpg' not in fmt:
            if self.format != fmt:
                self.node.get_logger().warn(f'{self.topic}: รูปแบบ "{msg.format}" ไม่ใช่ JPEG (ตั้ง image_transport ให้ใช้ jpeg)')
            self.format = fmt
            return
        now = time.monotonic()
        with self.lock:
            self.frame = bytes(msg.data)
            self.frame_t = now
            self.frame_id += 1
            self.format = fmt
        self._fps_n += 1
        if now - self._fps_t0 >= 1.0:
            self.fps = self._fps_n / (now - self._fps_t0)
            self._fps_n, self._fps_t0 = 0, now

    def _acquire(self):
        with self.lock:
            self.viewers += 1
            if self.sub is None:
                qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT)
                self.sub = self.node.create_subscription(CompressedImage, self.topic, self._on_image, qos)
                self.node.get_logger().info(f'เริ่มรับภาพกล้องจาก {self.topic}')

    def _release(self):
        with self.lock:
            self.viewers = max(0, self.viewers - 1)
            if self.viewers == 0 and self.sub is not None:
                self.node.destroy_subscription(self.sub)
                self.sub = None
                self.fps = 0.0
                self.node.get_logger().info('ไม่มีคนดูกล้อง -> หยุดรับภาพ')

    def status(self):
        age = time.monotonic() - self.frame_t if self.frame_t else None
        return {'topic': self.topic, 'viewers': self.viewers, 'fps': round(self.fps, 1),
                'age': round(age, 2) if age is not None else None,
                'live': age is not None and age < 2.0, 'format': self.format}

    # ---- HTTP ----
    async def handle_status(self, _request):
        return web.json_response(self.status(), headers={'Cache-Control': 'no-cache'})

    async def handle_snapshot(self, _request):
        with self.lock:
            frame = self.frame
        if frame is None:
            raise web.HTTPServiceUnavailable(text='ยังไม่มีภาพจากกล้อง')
        return web.Response(body=frame, content_type='image/jpeg', headers={'Cache-Control': 'no-cache'})

    async def handle_mjpeg(self, request):
        resp = web.StreamResponse(headers={
            'Content-Type': f'multipart/x-mixed-replace; boundary={self.BOUNDARY}',
            'Cache-Control': 'no-cache, no-store', 'Pragma': 'no-cache',
        })
        await resp.prepare(request)
        self._acquire()
        sent_id, min_dt = -1, 1.0 / max(self.max_fps, 1.0)
        try:
            while True:
                with self.lock:
                    frame, fid = self.frame, self.frame_id
                if frame is not None and fid != sent_id:
                    sent_id = fid
                    await resp.write(
                        f'--{self.BOUNDARY}\r\nContent-Type: image/jpeg\r\n'
                        f'Content-Length: {len(frame)}\r\n\r\n'.encode() + frame + b'\r\n')
                    await asyncio.sleep(min_dt)
                else:
                    await asyncio.sleep(0.02)
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        except Exception:  # noqa: BLE001  (client ปิดหน้า)
            pass
        finally:
            self._release()
        return resp


class WebServerNode(Node):
    def __init__(self):
        super().__init__('web_server')
        self.declare_parameter('host', '0.0.0.0')
        self.declare_parameter('port', 8443)
        self.declare_parameter('use_https', True)
        self.declare_parameter('cert_file', '~/.config/voice_control/cert.pem')
        self.declare_parameter('key_file', '~/.config/voice_control/key.pem')
        self.declare_parameter('auto_cert', True)
        self.declare_parameter('web_dir', '')
        self.declare_parameter('sample_rate', 16000)
        self.declare_parameter('rosbridge_url', 'ws://127.0.0.1:9090')
        self.declare_parameter('camera_topic', '/image_raw')     # ใช้ <topic>/compressed (JPEG)
        self.declare_parameter('camera_max_fps', 15.0)
        self.declare_parameter('bag_dir', '~/bags')                       # Data Analyzer: ที่เก็บ bag ที่อัดจากหน้าเว็บ
        self.declare_parameter('bag_readonly_dirs', ['~/rosbag_data'])    # bag เดิม (เปิดดูได้ ลบไม่ได้)
        self.declare_parameter('robot_xacro', '~/lulugang/src/lulugang_description/urdf/robots/lulugang.urdf.xacro')
        self.declare_parameter('max_audio_sec', 15.0)
        # เก็บเสียงที่อัดจากมือถือ N ไฟล์ล่าสุด (WAV) ไว้ฟังย้อนหลังเวลา ASR ถอดผิด; 0 = ไม่เก็บ
        self.declare_parameter('save_utterances', 30)
        self.declare_parameter('utterance_dir', '~/.cache/voice_control/utterances')
        # ภาษาที่พูดกับหุ่น th | en | zh (เลือกบนหน้าเว็บ; จำค่าล่าสุดไว้ใน language_file)
        self.declare_parameter('language', 'th')
        self.declare_parameter('language_file', '~/.cache/voice_control/language')
        self.declare_parameter('quick_commands', [
            'เดินหน้า 1 เมตร', 'ถอยหลัง 0.5 เมตร', 'สไลด์ซ้าย 0.5 เมตร',
            'สไลด์ขวา 0.5 เมตร', 'เฉียงหน้าซ้าย', 'เฉียงหน้าขวา',
            'หมุนซ้าย 90 องศา', 'หมุนขวา 90 องศา', 'หมุนรอบตัว', 'เต้น', 'ส่าย'])

        self.pub_audio = self.create_publisher(Int16MultiArray, '/voice/audio', 10)
        self.pub_text = self.create_publisher(String, '/voice/text', 10)
        self.pub_stop = self.create_publisher(Empty, '/voice/stop', 10)
        self.pub_lang = self.create_publisher(String, '/voice/lang', QoSProfile(
            depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE))
        self.lang_file = os.path.expanduser(self.get_parameter('language_file').value)
        self.lang = self._load_lang()
        self.pub_lang.publish(String(data=self.lang))
        for topic, kind in (('/voice/text', 'text'), ('/voice/intent', 'intent'),
                            ('/voice/reply', 'reply'), ('/voice/status', 'status'),
                            ('/voice/asr_status', 'asr'), ('/voice/tts_status', 'tts'),
                            ('/voice/reply_partial', 'reply_partial'),
                            ('/yolo/status', 'yolo_status'),
                            ('/rdk/status', 'rdk')):          # rdk_monitor.py บนบอร์ด RDK X5
            self.create_subscription(String, topic, self._make_forwarder(kind), 10)
        # เสียงตอบ (WAV) จาก tts_node -> ส่งเป็น binary frame ให้มือถือเล่น
        self.create_subscription(UInt8MultiArray, '/voice/reply_audio', self._on_reply_audio, 10)

        # YOLO: subscribe /yolo/detections เฉพาะตอนมีหน้าเว็บเปิด YOLO อยู่ (yolo_node จะหยุดเองเมื่อไม่มีคนใช้)
        self.yolo_clients = set()
        self.yolo_sub = None
        self.yolo_lock = threading.Lock()

        self.loop = None
        self.ws_clients = set()
        self.last = {}   # สถานะล่าสุดของแต่ละประเภท ส่งให้ client ที่เพิ่งเชื่อมต่อ
        self._urdf_cache = None
        self.camera = CameraRelay(self)
        try:
            from .data_api import DataApi
            self.data_api = DataApi(self, self.get_parameter('bag_dir').value,
                                    list(self.get_parameter('bag_readonly_dirs').value))
        except Exception as e:  # noqa: BLE001  (ไม่มี rosbag2_py ฯลฯ -> หน้าอื่นยังใช้ได้)
            self.get_logger().warn(f'Data Analyzer ใช้ไม่ได้: {e!r}')
            self.data_api = None

    # ---------- ภาษา ----------
    def _load_lang(self):
        try:
            with open(self.lang_file) as f:
                return i18n.norm_lang(f.read())
        except OSError:
            return i18n.norm_lang(self.get_parameter('language').value)

    def set_lang(self, lang):
        lang = i18n.norm_lang(lang)
        if lang != self.lang:
            self.lang = lang
            try:
                os.makedirs(os.path.dirname(self.lang_file), exist_ok=True)
                with open(self.lang_file, 'w') as f:
                    f.write(lang)
            except OSError as e:
                self.get_logger().warn(f'บันทึกภาษาไม่ได้: {e}')
            self.get_logger().info(f'ภาษา -> {i18n.LANG_NAMES[lang]}')
        self.pub_lang.publish(String(data=lang))
        self.broadcast({'type': 'lang', 'data': lang})

    # ---------- ROS -> browser ----------
    def _make_forwarder(self, kind):
        def cb(msg):
            data = msg.data
            if kind == 'reply':                  # คำตอบของระบบเป็นไทย -> แปลเป็นภาษาที่เลือก (ตรงกับที่ tts พูด)
                data = i18n.reply(data, self.lang)
            if kind in ('intent', 'status', 'asr', 'tts', 'yolo_status', 'rdk'):
                try:
                    data = json.loads(data)
                except json.JSONDecodeError:
                    pass
            payload = {'type': kind, 'data': data}
            if not (kind == 'status' and isinstance(data, dict) and data.get('state') == 'idle'):
                self.last[kind] = payload
            self.broadcast(payload)
        return cb

    def _set_yolo(self, ws, on):
        with self.yolo_lock:
            (self.yolo_clients.add if on else self.yolo_clients.discard)(ws)
            if self.yolo_clients and self.yolo_sub is None:
                self.yolo_sub = self.create_subscription(String, '/yolo/detections', self._on_yolo, 1)
            elif not self.yolo_clients and self.yolo_sub is not None:
                self.destroy_subscription(self.yolo_sub)
                self.yolo_sub = None

    def _on_yolo(self, msg):
        if self.loop is None:
            return
        try:
            data = json.loads(msg.data)
        except json.JSONDecodeError:
            return
        text = json.dumps({'type': 'yolo', 'data': data}, ensure_ascii=False)
        for ws in list(self.yolo_clients):
            asyncio.run_coroutine_threadsafe(self._safe_send(ws, text), self.loop)

    def _on_reply_audio(self, msg):
        if self.loop is None or not self.ws_clients:
            return
        data = bytes(msg.data)
        for ws in list(self.ws_clients):
            asyncio.run_coroutine_threadsafe(self._safe_send_bytes(ws, data), self.loop)

    async def _safe_send_bytes(self, ws, data):
        try:
            await ws.send_bytes(data)
        except Exception:  # noqa: BLE001  (client หลุด)
            self.ws_clients.discard(ws)

    def _save_utterance(self, buf, sr):
        keep = int(self.get_parameter('save_utterances').value)
        if keep <= 0:
            return ''
        d = os.path.expanduser(self.get_parameter('utterance_dir').value)
        try:
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, time.strftime('utt_%Y%m%d_%H%M%S') + f'_{int(time.time() * 1000) % 1000:03d}.wav')
            with wave.open(path, 'wb') as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(sr)
                w.writeframes(buf.tobytes())
            old = sorted(f for f in os.listdir(d) if f.startswith('utt_') and f.endswith('.wav'))
            for f in old[:-keep]:
                os.remove(os.path.join(d, f))
            return path
        except OSError as e:
            self.get_logger().warning(f'เก็บไฟล์เสียงไม่ได้: {e}')
            return ''

    def broadcast(self, payload):
        if self.loop is None or not self.ws_clients:
            return
        text = json.dumps(payload, ensure_ascii=False)
        for ws in list(self.ws_clients):
            asyncio.run_coroutine_threadsafe(self._safe_send(ws, text), self.loop)

    async def _safe_send(self, ws, text):
        try:
            await ws.send_str(text)
        except Exception:  # noqa: BLE001  (client หลุด)
            self.ws_clients.discard(ws)

    # ---------- browser -> ROS ----------
    async def handle_ws(self, request):
        ws = web.WebSocketResponse(heartbeat=10.0, max_msg_size=4 * 1024 * 1024)
        await ws.prepare(request)
        self.ws_clients.add(ws)
        peer = request.remote
        self.get_logger().info(f'มือถือเชื่อมต่อ: {peer}')
        await ws.send_json({
            'type': 'hello',
            'sample_rate': self.get_parameter('sample_rate').value,
            'quick_commands': list(self.get_parameter('quick_commands').value),
            'lang': self.lang,
        })
        for payload in self.last.values():
            await ws.send_str(json.dumps(payload, ensure_ascii=False))

        sr = int(self.get_parameter('sample_rate').value)
        max_samples = int(self.get_parameter('max_audio_sec').value * sr)
        buf = array('h')
        recording = False
        try:
            async for msg in ws:
                if msg.type == WSMsgType.BINARY:
                    if recording and len(buf) < max_samples:
                        chunk = array('h')
                        chunk.frombytes(msg.data[: len(msg.data) // 2 * 2])
                        buf.extend(chunk[: max_samples - len(buf)])
                elif msg.type == WSMsgType.TEXT:
                    try:
                        cmd = json.loads(msg.data)
                    except json.JSONDecodeError:
                        continue
                    t = cmd.get('type')
                    if t == 'stop':
                        # ทางด่วน: ไม่ผ่าน ASR/LLM
                        self.pub_stop.publish(Empty())
                        recording = False
                        buf = array('h')
                        self.get_logger().warn(f'STOP จากมือถือ {peer}')
                    elif t == 'start':
                        recording = True
                        buf = array('h')
                    elif t == 'cancel':
                        recording = False
                        buf = array('h')
                    elif t == 'end':
                        recording = False
                        secs = len(buf) / sr
                        st = audio_stats(buf.tobytes()) if len(buf) else {}
                        await ws.send_json({'type': 'audio', 'seconds': round(secs, 2), **st})
                        if len(buf):
                            path = self._save_utterance(buf, sr)
                            if self.pub_audio.get_subscription_count() == 0:
                                # ไม่มี asr_node (เช่น รันด้วย start_asr:=false) -> เสียงจะหายเงียบ ต้องบอกผู้ใช้
                                await ws.send_json({'type': 'asr', 'data': {
                                    'state': 'missing', 'empty': True,
                                    'note': 'ไม่มีตัวถอดเสียง (asr_node ไม่ได้รัน) — เปิดด้วย start_asr:=true'}})
                                self.get_logger().warn(
                                    f'ได้เสียง {secs:.2f} s แต่ไม่มี asr_node รับ /voice/audio (start_asr:=false?)')
                            out = Int16MultiArray()
                            out.data = buf
                            self.pub_audio.publish(out)
                            self.get_logger().info(
                                f'ส่งเสียง {secs:.2f} s ให้ ASR · peak {st["peak_db"]} dBFS · พูด {st["rms_db"]} dBFS'
                                f' · clip {st["clip"] * 100:.1f}%{" · " + st["advice"] if st["advice"] else ""}'
                                f'{" · " + path if path else ""}')
                        buf = array('h')
                    elif t == 'yolo':
                        self._set_yolo(ws, bool(cmd.get('on')))
                    elif t == 'lang':
                        self.set_lang(str(cmd.get('lang', '')))
                    elif t == 'text':
                        text = str(cmd.get('text', '')).strip()[:200]
                        if text:
                            self.pub_text.publish(String(data=text))
                elif msg.type == WSMsgType.ERROR:
                    break
        finally:
            self.ws_clients.discard(ws)
            self._set_yolo(ws, False)
            self.get_logger().info(f'มือถือตัดการเชื่อมต่อ: {peer}')
        return ws

    # ---------- HTTP ----------
    def build_app(self):
        web_dir = self.get_parameter('web_dir').value
        if not web_dir:
            # 1) --symlink-install: ใช้ web_ui/dist ใน source ตรงๆ (npm run build แล้วเห็นผลทันที)
            # 2) share/web_ui ที่ติดตั้งแล้ว  3) หน้าเดิม share/web
            src_pkg = os.path.dirname(os.path.realpath(package_share('package.xml')))
            for cand in (os.path.join(src_pkg, 'web_ui', 'dist'), package_share('web_ui')):
                if os.path.isfile(os.path.join(cand, 'index.html')):
                    web_dir = cand
                    break
            else:
                web_dir = package_share('web')
        classic_dir = package_share('web')
        self.get_logger().info(f'เสิร์ฟหน้าเว็บจาก {web_dir}')
        app = web.Application()

        def safe_join(base, rel):
            """join แบบกัน path traversal (ไม่ resolve symlink เพราะ --symlink-install)"""
            rel = rel.lstrip('/')
            if not rel or any(part in ('..', '') for part in rel.split('/')) or '\\' in rel:
                return None
            path = os.path.normpath(os.path.join(base, rel))
            return path if path.startswith(os.path.normpath(base) + os.sep) else None

        def file_response(path, cache=False):
            if not path or not os.path.isfile(path):
                raise web.HTTPNotFound()
            # หน้าเว็บ: no-cache (ตรวจกับ server ทุกครั้ง ได้ 304 ถ้าไม่เปลี่ยน); mesh: cache 1 ชม.
            headers = {'Cache-Control': 'public, max-age=3600' if cache else 'no-cache'}
            return web.FileResponse(path, headers=headers)

        async def index(_request):
            return file_response(os.path.join(web_dir, 'index.html'))

        async def classic(request):
            name = request.match_info.get('name') or 'index.html'
            return file_response(safe_join(classic_dir, name))

        async def static(request):
            rel = request.match_info['path']
            # vite ใส่ hash ในชื่อไฟล์ใต้ assets/ -> cache ได้ถาวร
            return file_response(safe_join(web_dir, rel))

        async def robot_description(_request):
            urdf = self.robot_urdf()
            if not urdf:
                raise web.HTTPNotFound(text='ไม่พบ URDF (ตั้ง parameter robot_xacro)')
            return web.Response(text=urdf, content_type='application/xml')

        async def pkg_file(request):
            """package://<pkg>/<path> -> ไฟล์ใน share ของแพ็กเกจ (เฉพาะไฟล์ mesh/texture)"""
            pkg, rel = request.match_info['pkg'], request.match_info['path']
            if os.path.splitext(rel)[1].lower() not in MESH_EXTS:
                raise web.HTTPForbidden()
            try:
                from ament_index_python.packages import get_package_share_directory
                base = get_package_share_directory(pkg)
            except Exception:  # noqa: BLE001
                base = self.extra_package_dirs().get(pkg)
            if not base:
                raise web.HTTPNotFound()
            return file_response(safe_join(base, rel), cache=True)

        async def abs_file(request):
            """file:///abs/path ใน URDF -> อนุญาตเฉพาะไฟล์ mesh ที่อยู่ใต้ share/ หรือ src/ ของ workspace ROS"""
            path = '/' + request.match_info['path'].lstrip('/')
            path = os.path.normpath(path)
            if os.path.splitext(path)[1].lower() not in MESH_EXTS:
                raise web.HTTPForbidden()
            if not any(path.startswith(os.path.normpath(r) + os.sep) for r in self.mesh_roots()):
                raise web.HTTPForbidden()
            return file_response(path, cache=True)

        # Data Analyzer (/analyzer): API ต้องลงทะเบียนก่อน route จับทุกอย่าง '/{path}'
        if self.data_api is not None:
            self.data_api.register(app)

        async def analyzer(_request):
            return file_response(os.path.join(web_dir, 'analyzer.html'))

        app.router.add_get('/analyzer', analyzer)
        app.router.add_get('/', index)
        app.router.add_get('/ws', self.handle_ws)
        app.router.add_get('/rosbridge', self.handle_rosbridge)
        app.router.add_get('/robot_description', robot_description)
        app.router.add_get('/camera.mjpg', self.camera.handle_mjpeg)
        app.router.add_get('/camera.jpg', self.camera.handle_snapshot)
        app.router.add_get('/camera/status', self.camera.handle_status)
        app.router.add_get('/pkg/{pkg}/{path:.+}', pkg_file)
        app.router.add_get('/file/{path:.+}', abs_file)
        app.router.add_get('/classic', classic)
        app.router.add_get('/classic/', classic)
        app.router.add_get('/static/{name}', classic)          # ไฟล์ของหน้าเดิม
        app.router.add_get('/{path:.+}', static)
        return app

    # ---------- URDF / mesh ----------
    def mesh_roots(self):
        roots = []
        for prefix in os.environ.get('AMENT_PREFIX_PATH', '').split(os.pathsep):
            if prefix:
                roots.append(os.path.join(prefix, 'share'))
                roots.append(os.path.join(os.path.dirname(prefix), 'src'))   # symlink-install
        xacro = self.resolve_xacro()
        if xacro:
            roots.append(os.path.dirname(os.path.dirname(os.path.dirname(xacro))))
        return roots

    def extra_package_dirs(self):
        """แพ็กเกจที่ยังไม่ได้ source (เช่น luna_mecanum_description จาก xacro ใน src/)"""
        xacro = self.resolve_xacro()
        if not xacro:
            return {}
        pkg_dir = os.path.dirname(os.path.dirname(os.path.dirname(xacro)))
        return {os.path.basename(pkg_dir): pkg_dir}

    def resolve_xacro(self):
        path = os.path.expanduser(self.get_parameter('robot_xacro').value or '')
        if path and os.path.isfile(path):
            return path
        try:
            from ament_index_python.packages import get_package_share_directory
            p = os.path.join(get_package_share_directory('luna_mecanum_description'),
                             'urdf', 'robots', 'mecanum.urdf.xacro')
            return p if os.path.isfile(p) else None
        except Exception:  # noqa: BLE001
            return None

    def robot_urdf(self):
        """URDF สำหรับโหมด preview (ตอนไม่มี robot_state_publisher) — รัน xacro ครั้งเดียวแล้วเก็บไว้"""
        if self._urdf_cache is not None:
            return self._urdf_cache
        xacro = self.resolve_xacro()
        if not xacro:
            self._urdf_cache = ''
            return ''
        env = dict(os.environ)
        pkg_dir = os.path.dirname(os.path.dirname(os.path.dirname(xacro)))
        # ให้ $(find luna_mecanum_description) ใช้ได้แม้ยังไม่ได้ source workspace ของหุ่น:
        # xacro อยู่ที่ <ws>/src/<pkg>/urdf/robots/x.xacro -> เพิ่ม <ws>/install/<pkg>
        pkg = os.path.basename(pkg_dir)
        ws = os.path.dirname(os.path.dirname(pkg_dir))
        installed = os.path.join(ws, 'install', pkg)
        if os.path.isdir(installed):
            env['AMENT_PREFIX_PATH'] = os.pathsep.join(
                [installed] + [p for p in [env.get('AMENT_PREFIX_PATH', '')] if p])
        try:
            out = subprocess.run(['xacro', xacro], capture_output=True, text=True,
                                 timeout=20, env=env, cwd=pkg_dir)
            self._urdf_cache = out.stdout if out.returncode == 0 else ''
            if out.returncode != 0:
                self.get_logger().warn(f'xacro ล้มเหลว: {out.stderr.strip()[:300]}')
        except (OSError, subprocess.SubprocessError) as e:
            self.get_logger().warn(f'รัน xacro ไม่ได้: {e}')
            self._urdf_cache = ''
        return self._urdf_cache

    # ---------- rosbridge proxy ----------
    async def handle_rosbridge(self, request):
        """wss://<pc>:8443/rosbridge -> ws://127.0.0.1:9090 (หน้า HTTPS ต่อ ws:// ตรงๆ ไม่ได้)"""
        import aiohttp
        url = self.get_parameter('rosbridge_url').value
        client = web.WebSocketResponse(heartbeat=20.0, max_msg_size=16 * 1024 * 1024)
        await client.prepare(request)
        try:
            async with aiohttp.ClientSession() as session:
                async with session.ws_connect(url, max_msg_size=16 * 1024 * 1024) as upstream:
                    async def pump(src, dst):
                        async for msg in src:
                            if msg.type == WSMsgType.TEXT:
                                await dst.send_str(msg.data)
                            elif msg.type == WSMsgType.BINARY:
                                await dst.send_bytes(msg.data)
                            else:
                                break
                    tasks = [asyncio.ensure_future(pump(client, upstream)),
                             asyncio.ensure_future(pump(upstream, client))]
                    _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                    for t in pending:
                        t.cancel()
        except Exception as e:  # noqa: BLE001
            self.get_logger().warn(f'ต่อ rosbridge ({url}) ไม่ได้: {e}', throttle_duration_sec=10.0)
            await client.close(code=1011, message=b'rosbridge unavailable')
        return client

    def ssl_context(self):
        if not self.get_parameter('use_https').value:
            return None
        cert = os.path.expanduser(self.get_parameter('cert_file').value)
        key = os.path.expanduser(self.get_parameter('key_file').value)
        if self.get_parameter('auto_cert').value:
            ensure_self_signed_cert(cert, key, self.get_logger())
        ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ctx.load_cert_chain(cert, key)
        return ctx


async def serve(node: WebServerNode):
    node.loop = asyncio.get_running_loop()
    runner = web.AppRunner(node.build_app(), access_log=None)
    await runner.setup()
    host = node.get_parameter('host').value
    port = int(node.get_parameter('port').value)
    ctx = node.ssl_context()
    site = web.TCPSite(runner, host, port, ssl_context=ctx)
    await site.start()
    scheme = 'https' if ctx else 'http'
    for ip in local_ips():
        node.get_logger().info(f'เปิดจากมือถือ: {scheme}://{ip}:{port}')
    while rclpy.ok():          # Ctrl+C -> rclpy shutdown -> ออกจาก loop
        await asyncio.sleep(0.5)
    await runner.cleanup()


def main(args=None):
    rclpy.init(args=args)
    node = WebServerNode()
    spin_thread = threading.Thread(target=rclpy.spin, args=(node,), daemon=True)
    spin_thread.start()
    try:
        asyncio.run(serve(node))
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        if node.data_api is not None:
            node.data_api.shutdown()    # ปิดการอัด bag ให้ metadata ครบ
        if rclpy.ok():
            rclpy.shutdown()
        spin_thread.join(timeout=2.0)   # ต้องหยุด spin ก่อน destroy ไม่งั้น abort
        node.destroy_node()
