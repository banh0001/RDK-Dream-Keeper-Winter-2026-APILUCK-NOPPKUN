# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""tts_node: /voice/reply (ข้อความ) -> /voice/reply_audio (WAV bytes) ให้มือถือเล่นเสียงตอบ

engine (parameter)
  auto  : ใช้ gtts ก่อน ถ้าเน็ตหลุด/ช้าเกิน gtts_timeout ใช้ mms แทน  — ค่าเริ่มต้น
  gtts  : Google Translate TTS (ต้องมีอินเทอร์เน็ต, ชัด, ~0.3-0.9 s)
  mms   : facebook/mms-tts-tha (VITS, ออฟไลน์, ~145 MB, วรรณยุกต์เพี้ยนบ้าง, ~1.3-2.3 s บน CPU)
ตัวเลขในข้อความจะถูกแปลงเป็นคำอ่านไทยก่อน ("90" -> "เก้าสิบ")

play_on_robot: true = เล่นเสียงที่ลำโพงของเครื่องที่รัน node นี้ด้วย (ใช้ aplay)
"""
import hashlib
import io
import json
import os
import shutil
import subprocess
import threading
import time
import wave

import numpy as np
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import String, UInt8MultiArray

from . import i18n
from .config_utils import load_dances
from .intent_schema import describe_intent
from .thai_numbers import spell_numbers_thai


def pcm_to_wav(samples: np.ndarray, sr: int) -> bytes:
    """float [-1,1] หรือ int16 -> WAV 16-bit mono"""
    if samples.dtype != np.int16:
        samples = (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(samples.astype('<i2').tobytes())
    return buf.getvalue()


class MmsEngine:
    name = 'mms'

    def __init__(self, model_id, speaking_rate=1.0):
        import torch
        from transformers import AutoTokenizer, VitsModel
        self.torch = torch
        self.tok = AutoTokenizer.from_pretrained(model_id)
        self.model = VitsModel.from_pretrained(model_id).eval()
        self.model.speaking_rate = float(speaking_rate)
        self.sr = int(self.model.config.sampling_rate)
        self.torch.manual_seed(0)          # เสียงเหมือนเดิมทุกครั้ง

    def synth(self, text) -> bytes:
        if i18n.tts_lang(text) != 'th':
            raise ValueError('เสียงออฟไลน์ (MMS) พูดได้แค่ภาษาไทย')
        inputs = self.tok(text, return_tensors='pt')
        if inputs['input_ids'].shape[-1] == 0:
            raise ValueError('ไม่มีตัวอักษรที่โมเดลอ่านได้')
        with self.torch.no_grad():
            wav = self.model(**inputs).waveform[0].cpu().numpy()
        return pcm_to_wav(wav, self.sr)


class GttsEngine:
    name = 'gtts'

    def __init__(self, timeout=3.0):
        import soundfile  # noqa: F401  ใช้ถอด mp3 (libsndfile >= 1.1)
        from gtts import gTTS  # noqa: F401
        self.timeout = float(timeout)

    def synth(self, text) -> bytes:
        import soundfile as sf
        from gtts import gTTS
        mp3 = io.BytesIO()
        gTTS(text, lang=i18n.tts_lang(text), timeout=self.timeout).write_to_fp(mp3)   # ไทย / en / zh-CN
        mp3.seek(0)
        data, sr = sf.read(mp3, dtype='float32')
        if data.ndim > 1:
            data = data.mean(axis=1)
        return pcm_to_wav(data, sr)


class AutoEngine:
    """gtts (ชัด, ต้องมีเน็ต) -> ถ้าล้มเหลวใช้ mms (ออฟไลน์)

    gtts ล้มเหลวครั้งหนึ่ง -> ข้าม gtts ไป retry_after วินาที (ไม่ต้องรอ timeout ทุกประโยคตอนเน็ตหลุด)
    """
    name = 'auto'

    def __init__(self, gtts, mms, logger, retry_after=30.0):
        self.engines = [e for e in (gtts, mms) if e is not None]
        if not self.engines:
            raise RuntimeError('ไม่มี TTS engine ที่ใช้ได้')
        self.logger = logger
        self.last = None
        self.retry_after = retry_after
        self._skip_gtts_until = 0.0

    def synth(self, text) -> bytes:
        err = None
        for e in self.engines:
            if e.name == 'gtts' and time.monotonic() < self._skip_gtts_until and len(self.engines) > 1:
                continue
            try:
                wav = e.synth(text)
                if self.last != e.name:
                    self.logger.info(f'TTS ใช้ {e.name}')
                self.last = e.name
                return wav
            except Exception as ex:  # noqa: BLE001
                err = ex
                if e.name == 'gtts':
                    self._skip_gtts_until = time.monotonic() + self.retry_after
                    self.logger.warn(f'gtts ล้มเหลว ({type(ex).__name__}) -> ใช้เสียงออฟไลน์ '
                                     f'และข้าม gtts {self.retry_after:.0f} s')
                else:
                    self.logger.warn(f'TTS {e.name} ล้มเหลว ({ex!r})')
        raise RuntimeError(f'TTS ทุกตัวล้มเหลว: {err!r}')


def synth_tagged(engine, text):
    """คืน (wav, ชื่อ engine ที่สร้างเสียงจริง)"""
    wav = engine.synth(text)
    return wav, (engine.last if isinstance(engine, AutoEngine) else engine.name)


class DiskCache:
    """เก็บเสียงคุณภาพดี (gtts) ลงดิสก์ ใช้ได้แม้เน็ตหลุดหรือรีสตาร์ท"""

    def __init__(self, path):
        self.dir = os.path.expanduser(path)
        os.makedirs(self.dir, exist_ok=True)

    def _file(self, text):
        return os.path.join(self.dir, hashlib.sha1(text.encode('utf-8')).hexdigest() + '.wav')

    def get(self, text):
        try:
            with open(self._file(text), 'rb') as f:
                return f.read()
        except OSError:
            return None

    def put(self, text, wav):
        tmp = self._file(text) + '.tmp'
        try:
            with open(tmp, 'wb') as f:
                f.write(wav)
            os.replace(tmp, self._file(text))
        except OSError:
            pass


class TtsNode(Node):
    def __init__(self):
        super().__init__('tts_node')
        self.declare_parameter('engine', 'auto')                # auto | gtts | mms
        self.declare_parameter('gtts_timeout', 3.0)
        self.declare_parameter('model_id', 'facebook/mms-tts-tha')
        self.declare_parameter('speaking_rate', 1.0)
        self.declare_parameter('play_on_robot', False)
        self.declare_parameter('cache_size', 256)               # จำเสียงประโยคที่เคยพูด (ในหน่วยความจำ)
        self.declare_parameter('cache_dir', '~/.cache/voice_control/tts')   # เสียง gtts เก็บลงดิสก์
        self.declare_parameter('prewarm', True)                 # สร้างเสียงประโยคที่ใช้บ่อยไว้ล่วงหน้า
        self.declare_parameter('gtts_retry_after', 30.0)        # เน็ตหลุดแล้วข้าม gtts กี่วินาที
        self.declare_parameter('dances_file', '')

        self.pub_audio = self.create_publisher(UInt8MultiArray, '/voice/reply_audio', 10)
        self.pub_status = self.create_publisher(String, '/voice/tts_status', 10)
        self.create_subscription(String, '/voice/reply', self._on_reply, 10)
        self.lang = 'th'                  # ภาษาที่เลือกบนหน้าเว็บ: คำตอบไทยของระบบ -> แปลก่อนพูด
        self.create_subscription(String, '/voice/lang', self._on_lang, QoSProfile(
            depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE))
        self.create_timer(2.0, lambda: self._status(self._state))

        self.engine = None
        self._state = 'loading'
        self._cache = {}                  # เสียง gtts (คุณภาพดี) -> จำถาวร
        self._fallback_cache = {}         # เสียงออฟไลน์ -> ใช้เฉพาะตอน gtts ใช้ไม่ได้ ไม่ทับเสียงดี
        self._disk = None
        self._pending = None
        self._cv = threading.Condition()
        self._alive = True
        self._player = None
        self._thread = threading.Thread(target=self._worker, daemon=True)
        self._thread.start()

    def _status(self, state, **extra):
        self._state = state
        info = {'state': state, 'engine': getattr(self.engine, 'name', None), **extra}
        self.pub_status.publish(String(data=json.dumps(info, ensure_ascii=False)))

    def _load(self):
        gp = lambda n: self.get_parameter(n).value  # noqa: E731
        name = gp('engine')
        t0 = time.time()
        self.get_logger().info(f'กำลังโหลด TTS "{name}" ...')
        try:
            if name == 'mms':
                self.engine = MmsEngine(gp('model_id'), gp('speaking_rate'))
            elif name == 'gtts':
                self.engine = GttsEngine(gp('gtts_timeout'))
            elif name == 'auto':
                gt = mms = None
                try:
                    gt = GttsEngine(gp('gtts_timeout'))
                except Exception as e:  # noqa: BLE001
                    self.get_logger().warn(f'ใช้ gtts ไม่ได้: {e!r}')
                try:
                    mms = MmsEngine(gp('model_id'), gp('speaking_rate'))
                except Exception as e:  # noqa: BLE001
                    self.get_logger().warn(f'ใช้ mms ไม่ได้: {e!r}')
                self.engine = AutoEngine(gt, mms, self.get_logger(), gp('gtts_retry_after'))
            else:
                raise ValueError(f'engine "{name}" ไม่รู้จัก')
            self.engine.synth('พร้อม')                    # warm-up
        except Exception as e:  # noqa: BLE001
            self.get_logger().error(f'โหลด TTS ไม่สำเร็จ: {e!r} (มือถือจะใช้เสียงของเบราว์เซอร์แทน)')
            self.engine = None
            self._status('error', error=str(e))
            return False
        try:
            self._disk = DiskCache(gp('cache_dir'))
        except OSError as e:
            self.get_logger().warn(f'ใช้ cache บนดิสก์ไม่ได้: {e}')
        self.get_logger().info(f'โหลด TTS {name} สำเร็จ ({time.time() - t0:.1f} s)')
        self._status('ready')
        return True

    # ---------- cache ----------
    def _get_good(self, spoken):
        wav = self._cache.get(spoken)
        if wav is None and self._disk is not None:
            wav = self._disk.get(spoken)
            if wav is not None:
                self._cache[spoken] = wav
        return wav

    def _put(self, spoken, wav, used):
        limit = int(self.get_parameter('cache_size').value)
        target = self._cache if used == 'gtts' else self._fallback_cache
        if len(target) >= limit:
            target.pop(next(iter(target)))
        target[spoken] = wav
        if used == 'gtts' and self._disk is not None:
            self._disk.put(spoken, wav)

    def synth_cached(self, text):
        """คืน (wav, engine ที่ใช้, มาจาก cache หรือไม่)"""
        spoken = spell_numbers_thai(text) if i18n.tts_lang(text) == 'th' else text
        wav = self._get_good(spoken)
        if wav is not None:
            return wav, 'gtts', True
        try:
            wav, used = synth_tagged(self.engine, spoken)
        except Exception:
            # สร้างใหม่ไม่ได้เลย -> ใช้เสียงออฟไลน์ที่เคยสร้างไว้ (ถ้ามี)
            wav = self._fallback_cache.get(spoken)
            if wav is None:
                raise
            return wav, 'mms', True
        self._put(spoken, wav, used)
        return wav, used, False

    def _prewarm_phrases(self):
        """ประโยคตอบที่ใช้บ่อย (ตรงกับ describe_intent ของ intent_node)"""
        out = ['หยุดแล้วครับ', 'ไม่เข้าใจคำสั่ง']
        for d in (0.5, 1.0):
            for a, dirs in (('move', ('forward', 'backward')), ('strafe', ('left', 'right'))):
                out += [describe_intent({'action': a, 'dir': x, 'dist': d}) for x in dirs]
        out += [describe_intent({'action': 'diagonal', 'dir': x, 'dist': 0.5})
                for x in ('forward_left', 'forward_right', 'backward_left', 'backward_right')]
        out += [describe_intent({'action': 'rotate', 'dir': x, 'angle': a})
                for x in ('left', 'right') for a in (45.0, 90.0, 180.0, 360.0)]
        try:
            dances = load_dances(self.get_parameter('dances_file').value)
            titles = {n: d['title'] for n, d in dances.items()}
            out += [describe_intent({'action': 'dance', 'name': n}, titles) for n in dances]
        except Exception:  # noqa: BLE001
            pass
        return out

    def _prewarm(self):
        if not isinstance(self.engine, (AutoEngine, GttsEngine)):
            return
        made = 0
        for text in self._prewarm_phrases():
            if not self._alive or self._pending is not None:
                return                     # มีงานจริงเข้ามา -> หยุด prewarm
            spoken = spell_numbers_thai(text)
            if self._get_good(spoken) is not None:
                continue
            try:
                wav, used = synth_tagged(self.engine, spoken)
            except Exception:  # noqa: BLE001
                return
            if used != 'gtts':
                return                     # เน็ตหลุด -> ไม่เก็บเสียงออฟไลน์เป็น prewarm
            self._put(spoken, wav, used)
            made += 1
        if made:
            self.get_logger().info(f'เตรียมเสียงประโยคที่ใช้บ่อยไว้ล่วงหน้า {made} ประโยค')

    def _on_lang(self, msg):
        self.lang = i18n.norm_lang(msg.data)

    def _on_reply(self, msg):
        text = i18n.reply(msg.data.strip(), self.lang)
        if not text:
            return
        with self._cv:
            self._pending = text          # มีประโยคใหม่ระหว่างสังเคราะห์ -> พูดประโยคล่าสุด
            self._cv.notify()

    def _worker(self):
        if not self._load():
            return
        prewarmed = not self.get_parameter('prewarm').value
        while self._alive:
            with self._cv:
                while self._pending is None and self._alive:
                    if not prewarmed:
                        break
                    self._cv.wait(timeout=0.5)
                text, self._pending = self._pending, None
            if text is None:
                if not prewarmed:
                    prewarmed = True
                    self._prewarm()
                continue
            t0 = time.time()
            try:
                wav, used, cached = self.synth_cached(text)
            except Exception as e:  # noqa: BLE001
                self.get_logger().warn(f'สังเคราะห์เสียงไม่สำเร็จ "{text}": {e!r}')
                self._status('ready', error=str(e))
                continue
            ms = int((time.time() - t0) * 1000)
            msg = UInt8MultiArray()
            msg.data = wav
            self.pub_audio.publish(msg)
            self._status('ready', ms=ms, text=text, used=used, cached=cached)
            self.get_logger().info(
                f'TTS [{used}{", cache" if cached else ""}] ({ms} ms, {len(wav) // 1024} KB): "{text}"')
            if self.get_parameter('play_on_robot').value:
                self._play_local(wav)

    def _play_local(self, wav):
        if not shutil.which('aplay'):
            self.get_logger().warn('ไม่พบ aplay (sudo apt install alsa-utils)', once=True)
            return
        if self._player and self._player.poll() is None:
            self._player.terminate()      # ประโยคใหม่ตัดประโยคเก่า
        self._player = subprocess.Popen(['aplay', '-q', '-'], stdin=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL)
        try:
            self._player.stdin.write(wav)
            self._player.stdin.close()
        except BrokenPipeError:
            pass

    def destroy_node(self):
        self._alive = False
        with self._cv:
            self._cv.notify_all()
        self._thread.join(timeout=3.0)
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = TtsNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
