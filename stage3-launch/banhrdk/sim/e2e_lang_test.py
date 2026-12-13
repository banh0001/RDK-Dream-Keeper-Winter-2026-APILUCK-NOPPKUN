#!/usr/bin/env -S ${HOME}/banhrdk/.venv/bin/python
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""ทดสอบหลายภาษาผ่าน WebSocket เหมือนหน้าเว็บ (ต้องเปิด sim_nav.sh ไว้ และสร้างแผนที่ + มีจุดแล้ว หรือไม่ก็ได้)

  ~/banhrdk/.venv/bin/python e2e_lang_test.py                 # พิมพ์ข้อความ (ไม่ผ่าน ASR)
  ~/banhrdk/.venv/bin/python e2e_lang_test.py --audio         # สร้างเสียงพูดด้วย gTTS แล้วส่งเข้าไมค์ -> ทดสอบ ASR หลายภาษาด้วย
  ~/banhrdk/.venv/bin/python e2e_lang_test.py --port 8444
"""
import argparse
import asyncio
import io
import json
import ssl
import sys

import aiohttp
import numpy as np

CASES = [   # (ภาษา, ประโยค, คำที่ต้องมีในคำตอบ (ตัวใดตัวหนึ่ง))
    ('en', 'What places do you know?', ('saved places', 'No places')),
    ('en', 'Turn left 45 degrees', ('Turning left 45',)),
    ('en', 'Stop!', ('Stopped',)),
    ('en', 'Go to the bathroom', ('No place called bathroom',)),
    ('en', 'Find the bottle', ('bottle',)),
    ('zh', '有哪些地方', ('个地点', '还没有保存')),
    ('zh', '向右转九十度', ('向右转90度',)),
    ('zh', '停', ('已停止',)),
    ('zh', '去浴室', ('没有叫浴室',)),
    ('th', 'หยุด', ('หยุดแล้ว',)),
]
AUDIO = [('en', 'turn right ninety degrees', ('Turning right',)), ('en', 'stop', ('Stopped',)),
         ('zh', '向左转', ('向左转',)), ('zh', '停下', ('已停止',))]


def tts_pcm(text, lang):
    import soundfile as sf
    from gtts import gTTS
    mp3 = io.BytesIO()
    gTTS(text, lang={'en': 'en', 'zh': 'zh-CN', 'th': 'th'}[lang]).write_to_fp(mp3)
    mp3.seek(0)
    data, sr = sf.read(mp3, dtype='float32')
    if data.ndim > 1:
        data = data.mean(axis=1)
    n = int(len(data) * 16000 / sr)
    pcm = np.interp(np.linspace(0, len(data) - 1, n), np.arange(len(data)), data)
    pcm = np.concatenate([np.zeros(3200), pcm, np.zeros(3200)])
    return (np.clip(pcm, -1, 1) * 32000).astype('<i2').tobytes()


async def main(a):
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    ok_all = True
    async with aiohttp.ClientSession() as s, s.ws_connect(f'wss://127.0.0.1:{a.port}/ws', ssl=ctx) as ws:
        q = asyncio.Queue()

        async def reader():
            async for m in ws:
                if m.type == aiohttp.WSMsgType.TEXT:
                    await q.put(json.loads(m.data))
        task = asyncio.create_task(reader())

        async def wait(kinds, sec):
            out = []
            end = asyncio.get_event_loop().time() + sec
            while True:
                left = end - asyncio.get_event_loop().time()
                if left <= 0:
                    return out
                try:
                    m = await asyncio.wait_for(q.get(), left)
                except asyncio.TimeoutError:
                    return out
                if m.get('type') in kinds:
                    out.append(m)
                    if m['type'] == 'reply':
                        return out

        async def set_lang(lang):
            await ws.send_json({'type': 'lang', 'lang': lang})
            got = await wait(('lang',), 3)
            return got and got[-1]['data'] == lang

        cur = None
        cases = AUDIO if a.audio else CASES
        for lang, text, want in cases:
            if lang != cur:
                print(f'\n--- ภาษา {lang}: {"ok" if await set_lang(lang) else "ตั้งภาษาไม่ได้!"}')
                cur = lang
                while not q.empty():
                    q.get_nowait()
            if a.audio:
                pcm = tts_pcm(text, lang)
                await ws.send_json({'type': 'start'})
                for i in range(0, len(pcm), 6400):
                    await ws.send_bytes(pcm[i:i + 6400])
                await ws.send_json({'type': 'end'})
                got = await wait(('text', 'reply', 'asr'), a.timeout)
                heard = next((m['data'] for m in got if m['type'] == 'text'), '—')
                asr = [m['data'] for m in got if m['type'] == 'asr' and m['data'].get('ms')]
                ms = asr[-1]['ms'] if asr else '?'
                print(f'  🔊 "{text}"  ->  ASR ({ms} ms): "{heard}"')
            else:
                await ws.send_json({'type': 'text', 'text': text})
                got = await wait(('reply',), a.timeout)
                print(f'  🗣 {text}')
            r = next((m['data'] for m in got if m['type'] == 'reply'), '(ไม่มีคำตอบ)')
            ok = any(w in r for w in want)
            ok_all &= ok
            print(f'  {"✅" if ok else "❌"} 🤖 {r}')
            await asyncio.sleep(0.5)
        await set_lang('th')
        task.cancel()
    print('\nสรุป:', 'ผ่านทั้งหมด' if ok_all else 'มีข้อที่ไม่ผ่าน')
    return 0 if ok_all else 1


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8444)
    ap.add_argument('--audio', action='store_true')
    ap.add_argument('--timeout', type=float, default=90.0)
    sys.exit(asyncio.run(main(ap.parse_args())))
