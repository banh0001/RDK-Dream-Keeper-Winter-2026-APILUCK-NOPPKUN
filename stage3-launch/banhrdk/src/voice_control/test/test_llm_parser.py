# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""ทดสอบ OllamaIntentParser กับ mock server ที่ทำตัวเหมือน Ollama /api/chat (ไม่ต้องมี Ollama จริง)"""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from voice_control.llm_parser import LLMError, OllamaIntentParser

RESPONSES = {
    'ขยับไปข้างหน้าอีกนิด': '{"action":"move","dir":"forward","dist":0.2,"angle":null,"speed":null,"name":null}',
    'โชว์หน่อย': '{"action":"dance","name":"shake"}',
    'กินข้าวยัง': '{"action":"unknown"}',
    'ท่าแปลก': '{"action":"dance","name":"moonwalk"}',
    'พัง': 'นี่ไม่ใช่ JSON',
    'ไกลมาก': '{"action":"move","dir":"forward","dist":500}',
    'ช้า': 'SLEEP',
}


class Handler(BaseHTTPRequestHandler):
    last_body = None

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        Handler.last_body = body
        text = body['messages'][-1]['content']
        content = RESPONSES.get(text, '{"action":"unknown"}')
        if content == 'SLEEP':
            time.sleep(1.5)
            content = '{"action":"stop"}'
        out = json.dumps({'message': {'role': 'assistant', 'content': content}}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


@pytest.fixture(scope='module')
def server():
    srv = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{srv.server_address[1]}'
    srv.shutdown()


@pytest.fixture
def llm(server):
    return OllamaIntentParser(url=server, timeout=1.0, dance_names=['dance', 'shake'])


def test_valid(llm):
    assert llm.parse('ขยับไปข้างหน้าอีกนิด') == {'action': 'move', 'dir': 'forward', 'dist': 0.2}
    body = Handler.last_body
    assert body['format'] == 'json' and body['think'] is False and body['stream'] is False
    assert body['model'] == 'qwen3:4b'
    assert 'shake' in body['messages'][0]['content']


def test_dance(llm):
    assert llm.parse('โชว์หน่อย') == {'action': 'dance', 'name': 'shake'}


@pytest.mark.parametrize('text', ['กินข้าวยัง', 'ท่าแปลก', 'พัง', 'ไกลมาก'])
def test_rejected(llm, text):
    assert llm.parse(text) is None


def test_timeout(llm):
    t0 = time.time()
    with pytest.raises(LLMError):
        llm.parse('ช้า')
    assert time.time() - t0 < 1.4


def test_no_server():
    with pytest.raises(LLMError):
        OllamaIntentParser(url='http://127.0.0.1:9', timeout=0.5).parse('อะไรก็ได้')
