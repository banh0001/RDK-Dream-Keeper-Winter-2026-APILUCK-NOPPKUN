# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""asr_node: /voice/audio (std_msgs/Int16MultiArray, PCM 16 kHz mono) -> /voice/text

engine (parameter)
  typhoon_realtime : typhoon-ai/typhoon-asr-realtime  (NeMo FastConformer-Transducer, 114M)
  whisper          : typhoon-ai/typhoon-whisper-turbo (transformers pipeline) — fallback

โหลดโมเดลใน background thread ตอนเริ่ม; ระหว่างนั้นสถานะ /voice/asr_status = loading
ภาษา (/voice/lang จากหน้าเว็บ): th = engine ข้างบน · en / zh = Whisper หลายภาษา (multilang_model_id)
  โหลดครั้งแรกตอนสลับภาษา แล้วเก็บไว้ทั้งสองตัว
ถ้าโหลด engine หลักไม่สำเร็จและ fallback_on_error = true จะลองใช้ whisper แทน
"""
import json
import os
import tempfile
import threading
import time
import wave

import numpy as np
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Int16MultiArray, String


class TyphoonRealtimeEngine:
    name = 'typhoon_realtime'

    def __init__(self, model_id, device):
        import nemo.collections.asr as nemo_asr  # import หนัก ทำเมื่อใช้จริง
        import torch
        self.model = nemo_asr.models.ASRModel.from_pretrained(
            model_id, map_location=torch.device(device))
        self.model.eval()
        self._tmpdir = tempfile.mkdtemp(prefix='voice_asr_')

    def transcribe(self, pcm16: np.ndarray, sr: int) -> str:
        # เขียน WAV ชั่วคราว: ใช้ได้กับ NeMo ทุกเวอร์ชัน (บางเวอร์ชันไม่รับ numpy โดยตรง)
        path = os.path.join(self._tmpdir, 'utt.wav')
        with wave.open(path, 'wb') as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(pcm16.astype('<i2').tobytes())
        out = self.model.transcribe([path], batch_size=1, verbose=False)
        if isinstance(out, tuple):          # RNNT รุ่นเก่า: (best, all)
            out = out[0]
        first = out[0] if isinstance(out, (list, tuple)) and out else out
        return str(getattr(first, 'text', first) or '').strip()


class WhisperEngine:
    name = 'whisper'

    def __init__(self, model_id, device):
        import torch
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline
        use_cuda = device.startswith('cuda')
        dtype = torch.bfloat16 if use_cuda else torch.float32
        model = AutoModelForSpeechSeq2Seq.from_pretrained(
            model_id, torch_dtype=dtype, low_cpu_mem_usage=True, use_safetensors=True
        ).to(device)
        processor = AutoProcessor.from_pretrained(model_id)
        self.pipe = pipeline(
            'automatic-speech-recognition', model=model,
            tokenizer=processor.tokenizer, feature_extractor=processor.feature_extractor,
            max_new_tokens=128, chunk_length_s=30, torch_dtype=dtype, device=device)

    def transcribe(self, pcm16: np.ndarray, sr: int, language='thai') -> str:
        audio = pcm16.astype(np.float32) / 32768.0
        result = self.pipe({'raw': audio, 'sampling_rate': sr},
                           generate_kwargs={'language': language, 'task': 'transcribe'})
        return str(result.get('text', '')).strip()


class MultiWhisperEngine:
    """Whisper หลายภาษา (en/zh) สำหรับคำสั่งสั้นๆ: เรียก generate ตรง (เร็วกว่า pipeline ~2 เท่า)
    บน CPU quantize Linear เป็น int8 (เร็วขึ้นอีก ~15% ความแม่นเท่าเดิม)"""
    name = 'whisper_multilang'

    def __init__(self, model_id, device):
        import torch
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
        self.torch, self.device = torch, device
        model = AutoModelForSpeechSeq2Seq.from_pretrained(model_id, torch_dtype=torch.float32, low_cpu_mem_usage=True)
        if device == 'cpu':
            model = torch.ao.quantization.quantize_dynamic(model, {torch.nn.Linear}, dtype=torch.qint8)
        self.model = model.to(device).eval()
        self.proc = AutoProcessor.from_pretrained(model_id)

    def transcribe(self, pcm16: np.ndarray, sr: int, language='english') -> str:
        audio = pcm16.astype(np.float32) / 32768.0
        feats = self.proc(audio, sampling_rate=sr, return_tensors='pt').input_features.to(self.device)
        with self.torch.inference_mode():
            ids = self.model.generate(feats, language=language, task='transcribe', max_new_tokens=64)
        text = self.proc.batch_decode(ids, skip_special_tokens=True)[0].strip()
        return '' if is_hallucination(text) else text


# Whisper ชอบแต่งข้อความเหล่านี้ตอนเสียงเงียบ/มีแต่เสียงรบกวน
_HALLUCINATIONS = ('you', 'thank you', 'thanks for watching', 'thank you for watching', 'bye',
                   'subtitles by the amara.org community', '字幕由amara.org社区提供', '谢谢观看', '优优独播剧场')


def is_hallucination(text):
    t = text.strip().lower().strip(' .!?,。！？、')
    return t in _HALLUCINATIONS or '请不吝点赞' in t or 'amara.org' in t


class AsrNode(Node):
    def __init__(self):
        super().__init__('asr_node')
        self.declare_parameter('engine', 'typhoon_realtime')     # หรือ whisper
        self.declare_parameter('model_id', 'typhoon-ai/typhoon-asr-realtime')
        self.declare_parameter('whisper_model_id', 'typhoon-ai/typhoon-whisper-turbo')
        self.declare_parameter('fallback_on_error', True)
        self.declare_parameter('device', 'auto')                # auto | cpu | cuda
        self.declare_parameter('num_threads', 0)                # 0 = ค่าเริ่มต้นของ torch
        self.declare_parameter('sample_rate', 16000)
        self.declare_parameter('min_audio_sec', 0.3)
        self.declare_parameter('max_audio_sec', 15.0)
        self.declare_parameter('multilang_model_id', 'openai/whisper-small')   # en / zh (~1 GB RAM)

        gp = lambda n: self.get_parameter(n).value  # noqa: E731
        self.sr = int(gp('sample_rate'))
        self.min_samples = int(gp('min_audio_sec') * self.sr)
        self.max_samples = int(gp('max_audio_sec') * self.sr)

        self.pub_text = self.create_publisher(String, '/voice/text', 10)
        self.pub_status = self.create_publisher(String, '/voice/asr_status', 10)
        self.create_subscription(Int16MultiArray, '/voice/audio', self._on_audio, 10)
        self.lang = 'th'
        self.ml_engine = None             # Whisper หลายภาษา (โหลดเมื่อเลือก en/zh ครั้งแรก)
        self.ml_failed = False            # โหลดไม่ได้แล้ว -> ไม่ลองซ้ำ (ใช้ตัวไทยแทน)
        self.create_subscription(String, '/voice/lang', self._on_lang, QoSProfile(
            depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE))
        self.create_timer(2.0, lambda: self._status(self._state))

        self.engine = None
        self._state = 'loading'
        self._pending = None
        self._cv = threading.Condition()
        self._alive = True
        self._thread = threading.Thread(target=self._worker, daemon=True)
        self._thread.start()

    def _status(self, state, **extra):
        self._state = state
        info = {'state': state, 'engine': getattr(self.engine, 'name', None), **extra}
        self.pub_status.publish(String(data=json.dumps(info, ensure_ascii=False)))

    def _device(self):
        dev = self.get_parameter('device').value
        if dev == 'auto':
            try:
                import torch
                dev = 'cuda' if torch.cuda.is_available() else 'cpu'
            except ImportError:
                dev = 'cpu'
        return dev

    def _load(self):
        gp = lambda n: self.get_parameter(n).value  # noqa: E731
        n = int(gp('num_threads'))
        if n > 0:
            import torch
            torch.set_num_threads(n)
        device = self._device()
        order = [gp('engine')]
        if gp('fallback_on_error') and gp('engine') != 'whisper':
            order.append('whisper')
        for name in order:
            t0 = time.time()
            self.get_logger().info(f'กำลังโหลด ASR engine "{name}" บน {device} ...')
            self._status('loading', target=name)
            try:
                if name == 'typhoon_realtime':
                    self.engine = TyphoonRealtimeEngine(gp('model_id'), device)
                elif name == 'whisper':
                    self.engine = WhisperEngine(gp('whisper_model_id'), device)
                else:
                    raise ValueError(f'engine "{name}" ไม่รู้จัก')
                self.get_logger().info(f'โหลด {name} สำเร็จ ({time.time() - t0:.1f} s)')
                # warm-up ให้ครั้งแรกไม่ช้า
                self.engine.transcribe(np.zeros(self.sr // 2, dtype=np.int16), self.sr)
                self._status('ready')
                return True
            except Exception as e:  # noqa: BLE001
                self.get_logger().error(f'โหลด {name} ไม่สำเร็จ: {e!r}')
                self.engine = None
        self._status('error', error='โหลดโมเดล ASR ไม่สำเร็จ ดู log ของ asr_node')
        return False

    def _on_lang(self, msg):
        lang = (msg.data or 'th').strip().lower()[:2]
        self.lang = lang if lang in ('th', 'en', 'zh') else 'th'
        if self.lang != 'th':
            with self._cv:
                self._cv.notify()         # ให้ worker โหลด Whisper หลายภาษาไว้ก่อนผู้ใช้พูด

    def _ensure_multilang(self):
        if self.ml_engine is not None:
            return True
        if self.ml_failed:
            return False
        mid = self.get_parameter('multilang_model_id').value
        t0 = time.time()
        self.get_logger().info(f'กำลังโหลด ASR หลายภาษา {mid} (ครั้งแรกอาจต้องดาวน์โหลด) ...')
        self._status('loading', target=mid)
        try:
            eng = MultiWhisperEngine(mid, self._device())
            eng.transcribe(np.zeros(self.sr // 2, dtype=np.int16), self.sr, 'english')
            self.ml_engine = eng
        except Exception as e:  # noqa: BLE001
            self.get_logger().error(f'โหลด {mid} ไม่สำเร็จ: {e!r}')
            self.ml_failed = True
            self._status('ready', error=f'โหลดตัวถอดเสียงหลายภาษาไม่สำเร็จ: {e}')
            return False
        self.get_logger().info(f'โหลด {mid} สำเร็จ ({time.time() - t0:.1f} s)')
        self._status('ready')
        return True

    def _on_audio(self, msg: Int16MultiArray):
        pcm = np.asarray(msg.data, dtype=np.int16)
        if pcm.size < self.min_samples:
            self._status(self._state, note='เสียงสั้นเกินไป')
            return
        pcm = pcm[:self.max_samples]
        with self._cv:
            self._pending = pcm          # มีเสียงใหม่ระหว่างประมวลผล -> ใช้อันล่าสุด
            self._cv.notify()

    def _worker(self):
        if not self._load():
            return
        while self._alive:
            with self._cv:
                while self._pending is None and self._alive and (self.lang == 'th' or self.ml_engine or self.ml_failed):
                    self._cv.wait(timeout=0.5)
                pcm, self._pending = self._pending, None
            lang = self.lang
            if lang != 'th' and not self._ensure_multilang():
                lang = 'th'               # โหลดไม่ได้ -> ใช้ตัวไทยไปก่อน
            if pcm is None:
                continue
            self._status('busy', seconds=round(pcm.size / self.sr, 2))
            t0 = time.time()
            try:
                if lang == 'th':
                    text = self.engine.transcribe(pcm, self.sr)
                else:
                    text = self.ml_engine.transcribe(pcm, self.sr, {'en': 'english', 'zh': 'chinese'}[lang])
            except Exception as e:  # noqa: BLE001
                self.get_logger().error(f'ถอดเสียงไม่สำเร็จ: {e!r}')
                self._status('ready', error=str(e))
                continue
            ms = int((time.time() - t0) * 1000)
            self.get_logger().info(f'ASR {lang} ({ms} ms): "{text}"')
            if text:
                self.pub_text.publish(String(data=text))
            self._status('ready', ms=ms, text=text, empty=not text)

    def destroy_node(self):
        self._alive = False
        with self._cv:
            self._cv.notify_all()
        self._thread.join(timeout=3.0)   # รอ worker ออกก่อน ไม่งั้น torch abort ตอนปิด
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = AsrNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
        os._exit(0)   # กัน abort (exit -6) ตอนปิด ที่เกิดจาก thread ของ torch/NeMo
