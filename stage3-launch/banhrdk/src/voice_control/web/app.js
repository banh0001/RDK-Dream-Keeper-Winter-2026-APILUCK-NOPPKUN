// หน้าเว็บมือถือ: push-to-talk -> PCM 16 kHz ผ่าน WebSocket, ปุ่ม STOP, คำสั่งลัด, แสดงสถานะ pipeline
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const TARGET_RATE = 16000;
  const MIN_HOLD_MS = 300;

  let ws = null;
  let audioCtx = null, node = null, stream = null;
  let recording = false, pressStart = 0, endTimer = null;
  let reconnectDelay = 500;

  // ---------------- UI helpers ----------------
  const stages = ['audio', 'text', 'intent', 'motion'];
  function stage(name, state) {
    const el = $('st-' + name);
    el.classList.remove('active', 'ok', 'fail', 'skip');
    if (state) el.classList.add(state);
  }
  function resetPipeline() { stages.forEach((s) => stage(s, null)); setProgress(0); $('motion').textContent = ''; }
  function setProgress(p) { $('bar').style.width = Math.round(Math.max(0, Math.min(1, p)) * 100) + '%'; }
  function hint(t) { $('hint').textContent = t; }
  function pill(el, text, cls) { el.textContent = text; el.className = 'pill' + (cls ? ' ' + cls : ''); }

  // ---------------- เสียงตอบ ----------------
  // ถ้า tts_node บน PC พร้อม: เล่นไฟล์ WAV ที่ PC ส่งมา (เสียงไทยได้ทุกเครื่อง)
  // ถ้าไม่พร้อม: ใช้เสียงสังเคราะห์ของเบราว์เซอร์ (บางเครื่องไม่มีเสียงไทย)
  let serverTts = false;
  let playCtx = null, playing = null;
  function unlockPlayback() {
    // มือถือยอมให้เล่นเสียงหลังผู้ใช้แตะหน้าจอเท่านั้น -> สร้าง/resume AudioContext ตอนแตะครั้งแรก
    try {
      if (!playCtx) playCtx = new (window.AudioContext || window.webkitAudioContext)();
      if (playCtx.state === 'suspended') playCtx.resume();
    } catch (e) { /* ignore */ }
  }
  document.addEventListener('pointerdown', unlockPlayback, true);
  document.addEventListener('keydown', unlockPlayback, true);

  function stopReplyAudio() {
    if (playing) { try { playing.stop(); } catch (e) { /* ended */ } playing = null; }
    if ('speechSynthesis' in window) speechSynthesis.cancel();
  }
  async function playReplyAudio(buf) {
    if (!$('tts').checked) return;
    unlockPlayback();
    if (!playCtx) return;
    try {
      const audio = await playCtx.decodeAudioData(buf.slice(0));
      stopReplyAudio();
      const src = playCtx.createBufferSource();
      src.buffer = audio;
      src.connect(playCtx.destination);
      src.onended = () => { if (playing === src) playing = null; };
      src.start();
      playing = src;
    } catch (e) { console.warn('เล่นเสียงตอบไม่ได้', e); }
  }

  function speak(text) {
    if (serverTts) return;                       // รอไฟล์เสียงจาก PC แทน
    if (!$('tts').checked || !('speechSynthesis' in window) || !text) return;
    if (!speechSynthesis.getVoices().some((v) => v.lang.toLowerCase().startsWith('th'))) return;  // ไม่มีเสียงไทย -> ไม่พูด
    try {
      speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = 'th-TH';
      speechSynthesis.speak(u);
    } catch (e) { /* ไม่มีเสียงไทยก็ข้ามไป */ }
  }

  const ACTION_TH = { move: 'เดิน', strafe: 'สไลด์', diagonal: 'เฉียง', rotate: 'หมุน', dance: 'เต้น', stop: 'หยุด' };
  const DIR_TH = {
    forward: 'หน้า', backward: 'หลัง', left: 'ซ้าย', right: 'ขวา', forward_left: 'หน้าซ้าย',
    forward_right: 'หน้าขวา', backward_left: 'หลังซ้าย', backward_right: 'หลังขวา',
  };
  function intentText(it) {
    if (!it || it.action === 'unknown') return '❓ ไม่เข้าใจ';
    const parts = [ACTION_TH[it.action] || it.action];
    if (it.dir) parts.push(DIR_TH[it.dir] || it.dir);
    if (it.dist != null) parts.push(it.dist + ' ม.');
    if (it.angle != null) parts.push(it.angle + '°');
    if (it.speed != null) parts.push('@' + it.speed);
    if (it.name) parts.push(it.name);
    return parts.join(' ');
  }

  // ---------------- WebSocket ----------------
  function connect() {
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    ws = new WebSocket(`${proto}//${location.host}/ws`);
    ws.binaryType = 'arraybuffer';
    ws.onopen = () => {
      reconnectDelay = 500;
      pill($('conn'), 'เชื่อมต่อแล้ว', 'ok');
      $('mic').disabled = false;
      hint('กดค้างที่ปุ่มแล้วพูด ปล่อยเมื่อพูดจบ');
    };
    ws.onclose = () => {
      pill($('conn'), 'หลุดการเชื่อมต่อ', 'bad');
      $('mic').disabled = true;
      hint('กำลังเชื่อมต่อใหม่…');
      if (recording) stopRecording(true);
      setTimeout(connect, reconnectDelay);
      reconnectDelay = Math.min(5000, reconnectDelay * 2);
    };
    ws.onmessage = (ev) => {
      if (ev.data instanceof ArrayBuffer) { playReplyAudio(ev.data); return; }
      let m;
      try { m = JSON.parse(ev.data); } catch (e) { return; }
      handle(m);
    };
  }
  function send(obj) {
    if (ws && ws.readyState === WebSocket.OPEN) { ws.send(JSON.stringify(obj)); return true; }
    return false;
  }

  function handle(m) {
    const d = m.data;
    switch (m.type) {
      case 'hello':
        buildQuick(m.quick_commands || []);
        break;
      case 'audio':
        if (m.seconds > 0) { stage('audio', 'ok'); stage('text', 'active'); }
        else { stage('audio', 'fail'); hint('ไม่ได้รับเสียง'); }
        break;
      case 'asr':
        if (!d || typeof d !== 'object') break;
        if (d.state === 'ready') pill($('asr'), 'ASR: พร้อม' + (d.ms ? ` (${d.ms} ms)` : ''), 'ok');
        else if (d.state === 'busy') pill($('asr'), 'ASR: กำลังฟัง…', 'warn');
        else if (d.state === 'loading') pill($('asr'), 'ASR: กำลังโหลด', 'warn');
        else if (d.state === 'error') pill($('asr'), 'ASR: error', 'bad');
        if (d.state === 'ready' && d.empty) { stage('text', 'fail'); hint('ฟังไม่ออก ลองพูดใหม่อีกครั้ง'); }
        if (d.note) hint(d.note);
        break;
      case 'tts':
        serverTts = !!(d && d.state === 'ready');
        break;
      case 'text':
        $('heard').textContent = d;
        stage('text', 'ok'); stage('intent', 'active');
        break;
      case 'intent':
        $('intent').textContent = intentText(d);
        $('intent-src').textContent = d && d.source ? `ที่มา: ${d.source === 'llm' ? 'LLM (qwen3)' : 'keyword'}${d.error ? ' · ' + d.error : ''}` : '';
        if (!d || d.action === 'unknown') { stage('intent', 'fail'); }
        else { stage('intent', 'ok'); stage('motion', d.action === 'stop' ? 'ok' : 'active'); }
        break;
      case 'reply':
        $('reply').textContent = d;
        speak(d);
        break;
      case 'status':
        if (!d || typeof d !== 'object' || d.state === 'idle') break;
        if (d.state === 'running') {
          stage('motion', 'active');
          setProgress(d.progress || 0);
          $('motion').textContent = `กำลังทำ: ${d.desc || ''} ${d.duration ? '(' + d.duration + ' s)' : ''}`
            + (d.notes && d.notes.length ? ' · ' + d.notes.join(', ') : '');
        } else if (d.state === 'done') {
          stage('motion', 'ok'); setProgress(1); $('motion').textContent = 'เสร็จแล้ว ✓';
        } else if (d.state === 'stopped') {
          stage('motion', 'ok'); $('motion').textContent = '■ หยุดแล้ว';
        } else if (d.state === 'error') {
          stage('motion', 'fail'); $('motion').textContent = 'ผิดพลาด: ' + (d.reason || '');
        }
        break;
    }
  }

  // ---------------- Microphone ----------------
  async function ensureAudio() {
    if (node) return;
    if (!window.isSecureContext) throw new Error('ต้องเปิดผ่าน HTTPS ถึงจะใช้ไมค์ได้');
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: false },  // กัน Android เข้าโหมดโทรศัพท์
    });
    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    await audioCtx.audioWorklet.addModule('/static/pcm-worklet.js');
    const src = audioCtx.createMediaStreamSource(stream);
    node = new AudioWorkletNode(audioCtx, 'pcm-downsampler', {
      numberOfInputs: 1, numberOfOutputs: 0, processorOptions: { targetRate: TARGET_RATE },
    });
    node.port.onmessage = (e) => {
      if (e.data instanceof ArrayBuffer) {
        if (ws && ws.readyState === WebSocket.OPEN) ws.send(e.data);
      } else if (e.data && e.data.done) {
        finishUtterance();
      }
    };
    src.connect(node);
  }

  let pressed = false;
  async function startRecording() {
    if (recording) return;
    pressed = true;
    try {
      await ensureAudio();
      if (audioCtx.state === 'suspended') await audioCtx.resume();
    } catch (e) {
      hint('เปิดไมค์ไม่ได้: ' + e.message);
      return;
    }
    if (!pressed) { hint('อนุญาตไมค์แล้ว กดค้างอีกครั้งเพื่อพูด'); return; }  // ปล่อยปุ่มก่อนไมค์พร้อม
    if (!send({ type: 'start' })) { hint('ยังไม่ได้เชื่อมต่อ'); return; }
    recording = true;
    pressStart = performance.now();
    resetPipeline();
    stage('audio', 'active');
    stopReplyAudio();
    $('mic').classList.add('rec');
    hint('กำลังฟัง… ปล่อยปุ่มเมื่อพูดจบ');
    if (navigator.vibrate) navigator.vibrate(30);
    node.port.postMessage({ enabled: true });
  }

  let cancelUtterance = false;
  function stopRecording(cancel) {
    pressed = false;
    if (!recording) return;
    recording = false;
    $('mic').classList.remove('rec');
    cancelUtterance = cancel || performance.now() - pressStart < MIN_HOLD_MS;
    node.port.postMessage({ enabled: false });   // worklet จะ flush แล้วตอบ done
    clearTimeout(endTimer);
    endTimer = setTimeout(finishUtterance, 400); // กันกรณีไม่ได้รับ done
  }
  function finishUtterance() {
    if (endTimer === null) return;
    clearTimeout(endTimer);
    endTimer = null;
    if (cancelUtterance) {
      send({ type: 'cancel' });
      stage('audio', null);
      hint('กดค้างไว้ระหว่างพูดนะครับ');
    } else {
      send({ type: 'end' });
      hint('กำลังถอดเสียง…');
    }
  }

  // ---------------- Buttons ----------------
  const mic = $('mic');
  mic.addEventListener('pointerdown', (e) => { e.preventDefault(); mic.setPointerCapture(e.pointerId); startRecording(); });
  mic.addEventListener('pointerup', () => stopRecording(false));
  mic.addEventListener('pointercancel', () => stopRecording(true));
  mic.addEventListener('contextmenu', (e) => e.preventDefault());
  // ทดสอบบนคอม: กด Space ค้าง
  document.addEventListener('keydown', (e) => {
    if (e.code === 'Space' && !e.repeat && document.activeElement !== $('txt')) { e.preventDefault(); startRecording(); }
    if (e.code === 'Escape') doStop();
  });
  document.addEventListener('keyup', (e) => {
    if (e.code === 'Space' && document.activeElement !== $('txt')) { e.preventDefault(); stopRecording(false); }
  });

  function doStop() {
    if (recording) stopRecording(true);
    send({ type: 'stop' });
    if (navigator.vibrate) navigator.vibrate([60, 40, 60]);
    stopReplyAudio();
    stage('motion', 'ok');
    $('motion').textContent = '■ ส่งคำสั่งหยุดแล้ว';
  }
  $('stop').addEventListener('pointerdown', (e) => { e.preventDefault(); doStop(); });

  function sendText(text) {
    text = (text || '').trim();
    if (!text) return;
    if (!send({ type: 'text', text })) { hint('ยังไม่ได้เชื่อมต่อ'); return; }
    resetPipeline();
    stage('audio', 'skip');
    stage('text', 'active');
  }
  function buildQuick(cmds) {
    const box = $('quick');
    box.innerHTML = '';
    cmds.forEach((c) => {
      const b = document.createElement('button');
      b.textContent = c;
      b.addEventListener('click', () => sendText(c));
      box.appendChild(b);
    });
  }
  $('send').addEventListener('click', () => { sendText($('txt').value); $('txt').value = ''; });
  $('txt').addEventListener('keydown', (e) => { if (e.key === 'Enter') { sendText($('txt').value); $('txt').value = ''; } });

  connect();
})();
