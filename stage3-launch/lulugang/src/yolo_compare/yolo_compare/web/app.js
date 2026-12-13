// yolo_compare dashboard — vanilla JS, ไม่พึ่งอินเทอร์เน็ต
const $ = (s, el = document) => el.querySelector(s);
const KEYS = ['bpu', 'cpu'];
const COL = { bpu: '#141414', cpu: '#d23a1d', grid: '#dcd8cf', axis: '#66625a', ink2: '#141414', hot: '#d23a1d',
  pre: '#a8a397', infer: '#141414', post: '#d23a1d', paper: '#f3f1ec' };
const MONO = '"JetBrains Mono", "IBM Plex Mono", "DejaVu Sans Mono", ui-monospace, monospace';
let last = null, hist = [], showVideo = true, connected = false;

const fmt = (v, d = 1) => (v === null || v === undefined || Number.isNaN(v)) ? '—' : Number(v).toFixed(d);
async function api(path) { const r = await fetch(path, { cache: 'no-store' }); return r.json(); }
async function post(obj) {
  const r = await fetch('/api/control', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(obj) });
  return r.json();
}

// ---------------------------------------------------------------- engine cards
function card(k) { return $('#card-' + k); }
KEYS.forEach(k => {
  $('.en', card(k)).addEventListener('change', async e => {
    const r = await post({ action: 'enable', engine: k, enabled: e.target.checked });
    if (!r.ok) { alert(r.error); e.target.checked = !e.target.checked; }
  });
});
$('#show-video').addEventListener('change', e => { showVideo = e.target.checked; syncVideo(); });
$('#btn-reset').addEventListener('click', async () => { await post({ action: 'reset' }); hist = []; });

function syncVideo() {
  KEYS.forEach(k => {
    const c = card(k), img = $('img', c), box = $('.video', c), eng = last && last.engines[k];
    let msg = '';
    if (!eng) msg = 'ไม่ได้เปิด engine นี้ (--no-' + k + ')';
    else if (!eng.available) msg = 'ใช้งานไม่ได้: ' + (eng.error || '');
    else if (!showVideo) msg = 'ปิดการแสดงภาพ (ช่วยให้วัดผลแม่นขึ้น)';
    const want = msg ? '' : '/stream/' + k + '.mjpg';
    if ((img.dataset.src || '') !== want) { img.dataset.src = want; img.src = want || 'data:,'; }
    box.classList.toggle('off', !!msg);
    $('.msg', c).textContent = msg;
  });
}

// ---------------------------------------------------------------- render stats
function render(s) {
  last = s;
  $('#conf').textContent = s.conf + ' · NMS ' + s.nms;
  $('#chip-cam').textContent = s.cam.error ? s.cam.error : `${s.cam.src} · ${s.cam.w}×${s.cam.h} · ${fmt(s.cam.fps)} fps`;
  $('#chip-host').textContent = s.host;
  $('#win').textContent = `${s.window} วินาทีล่าสุด`;
  const E = s.engines;
  KEYS.forEach(k => {
    const c = card(k), e = E[k];
    const en = $('.en', c);
    if (!e) { en.disabled = true; return; }
    en.disabled = !e.available || s.bench.state === 'running';
    en.checked = e.enabled;
    $('.backend', c).textContent = e.available ? e.backend : 'ใช้ไม่ได้: ' + e.error;
    $('.fps', c).textContent = e.enabled ? fmt(e.fps, 1) : 'ปิด';
    $('.lat', c).textContent = fmt(e.total.mean, 1);
    $('.p95', c).textContent = fmt(e.total.p95, 1);
    $('.dets', c).textContent = fmt(e.dets, 1);
    $('.overlay', c).textContent = e.enabled ? `${fmt(e.fps, 1)} fps · ${fmt(e.total.mean, 1)} ms` : 'ปิดอยู่';
  });
  syncVideo();

  // verdict
  const b = E.bpu, c = E.cpu;
  const ok = b && c && b.total.mean && c.total.mean;
  if (ok) {
    const x = c.total.mean / b.total.mean;
    $('#v-speed').innerHTML = `<span class="x">×</span>${fmt(x >= 1 ? x : 1 / x, 1)}`;
    $('#v-speed').classList.toggle('b', x < 1);
    $('#v-speed-label').innerHTML = x >= 1 ? 'A · <b>BPU</b> เร็วกว่า B · CPU ต่อหนึ่งเฟรม'
      : 'B · <b class="b">CPU</b> เร็วกว่า A · BPU ต่อหนึ่งเฟรม';
    $('#v-speed-sub').textContent = `ค่าสด ขณะรันพร้อมกันทั้งสองฝั่ง (แย่ง CPU กัน) — ตัวเลขสำหรับรายงานให้ใช้ผลจากหัวข้อ 06`;
  } else {
    $('#v-speed').textContent = '—';
    $('#v-speed-label').textContent = 'รอข้อมูลจากทั้งสองฝั่ง';
    $('#v-speed-sub').textContent = 'เปิดทั้งสองฝั่ง หรือใช้การทดสอบ A/B ในหัวข้อ 06';
  }
  $('#v-lat').innerHTML = `<span class="c-bpu">${fmt(b && b.total.mean, 0)}</span> / <span class="c-cpu">${fmt(c && c.total.mean, 0)}</span> ms`;
  $('#v-cpu').textContent = `${fmt(s.sys.cpu, 0)}% / ${fmt(s.sys.proc_cpu / 100, 1)} คอร์`;
  $('#v-temp').textContent = s.sys.temp_max == null ? '—' : fmt(s.sys.temp_max, 1) + ' °C';
  $('#v-agree').textContent = s.agree.frames ? `${fmt(s.agree.agree_pct, 0)}%  IoU ${fmt(s.agree.mean_iou, 2)}` : '—';

  renderCmp(E);
  drawBreak($('#ch-break'), E);
  renderSys(s.sys);
  renderBench(s.bench);
}

function renderCmp(E) {
  const rows = [
    ['FPS', e => e.enabled ? e.fps : null, 1, 'hi'],
    ['ms ต่อเฟรม (เฉลี่ย)', e => e.total.mean, 1, 'lo'],
    ['ms ต่อเฟรม (p50)', e => e.total.p50, 1, 'lo'],
    ['ms ต่อเฟรม (p95)', e => e.total.p95, 1, 'lo'],
    ['pre ms', e => e.pre.mean, 2, 'lo'],
    ['infer ms', e => e.infer.mean, 2, 'lo'],
    ['post ms', e => e.post.mean, 2, 'lo'],
    ['CPU thread ms/เฟรม', e => e.thread_cpu_ms, 1, 'lo'],
    ['วัตถุ/เฟรม', e => e.dets, 2, ''],
    ['เฟรมทั้งหมด', e => e.frames, 0, ''],
  ];
  const tb = $('#cmp tbody');
  tb.innerHTML = rows.map(([name, f, d, better]) => {
    const vb = E.bpu ? f(E.bpu) : null, vc = E.cpu ? f(E.cpu) : null;
    const ratio = (vb && vc) ? vc / vb : null;
    let wb = '', wc = '';
    if (better && vb != null && vc != null) {
      const bWins = better === 'hi' ? vb > vc : vb < vc;
      wb = bWins ? 'win c-bpu' : ''; wc = bWins ? '' : 'win c-cpu';
    }
    return `<tr><td>${name}</td><td class="${wb}">${fmt(vb, d)}</td><td class="${wc}">${fmt(vc, d)}</td><td>${ratio ? '×' + fmt(ratio, 2) : '—'}</td></tr>`;
  }).join('');
}

function renderSys(y) {
  $('#s-cpu').textContent = fmt(y.cpu, 0) + '%';
  $('#s-proc').textContent = fmt(y.proc_cpu / 100, 2);
  $('#s-bpu').textContent = y.bpu == null ? 'ไม่มีข้อมูล' : fmt(y.bpu, 0) + '%';
  $('#s-mem').textContent = `${(y.mem_used_mb / 1024).toFixed(1)}/${(y.mem_total_mb / 1024).toFixed(1)} GB`;
  const f = y.freq_mhz || [];
  $('#s-freq').textContent = f.length ? `${Math.min(...f)}–${Math.max(...f)} MHz` : '—';
  const cores = $('#cores');
  if (cores.children.length !== y.cores.length) {
    cores.style.gridTemplateColumns = `repeat(${Math.min(y.cores.length, 16)}, 1fr)`;
    cores.innerHTML = y.cores.map((_, i) => `<div class="core"><i></i><span>${i}</span></div>`).join('');
  }
  y.cores.forEach((v, i) => {
    const el = cores.children[i];
    $('i', el).style.height = Math.min(100, v) + '%';
    $('span', el).textContent = `${Math.round(v)}%`;
    el.title = `คอร์ ${i}`;
  });
  $('#temps').innerHTML = Object.entries(y.temps || {}).map(([k, v]) => `<span>${k} <b>${fmt(v, 1)}°C</b></span>`).join(' · ')
    + ` · load <b>${(y.load || []).map(v => v.toFixed(2)).join(' ')}</b> · RSS <b>${fmt(y.rss_mb, 0)} MB</b>`;
}

// ---------------------------------------------------------------- bench
$('#btn-bench').addEventListener('click', async () => {
  const r = await post({ action: 'bench', seconds: Number($('#b-sec').value) });
  if (!r.ok) alert(r.error);
});
function renderBench(b) {
  const run = b.state === 'running';
  $('#btn-bench').disabled = run;
  $('#btn-bench').textContent = run ? 'กำลังวัด…' : 'เริ่มวัดผล';
  if (b.warmup) $('#b-warm').textContent = b.warmup;
  $('#b-bar').style.width = (100 * (b.progress || 0)) + '%';
  $('#b-phase').textContent = run ? `กำลังวัด — ${b.phase} — ${Math.round(100 * b.progress)}%`
    : b.state === 'done' ? 'วัดผลเสร็จแล้ว' : b.state === 'error' ? 'ผิดพลาด: ' + b.phase : 'ยังไม่ได้วัด';
  const tb = $('#bench tbody');
  const rows = [];
  (b.results || []).forEach(r => r.engines.forEach((k, i) => {
    const e = r[k], ag = r.agree;
    rows.push(`<tr><td>${i === 0 ? r.phase : ''}</td><td class="c-${k}">${k === 'bpu' ? 'A' : 'B'} · ${k.toUpperCase()}</td>
      <td>${fmt(e.fps, 2)}</td><td>${fmt(e.total.mean, 1)}</td><td>${fmt(e.total.p95, 1)}</td>
      <td>${fmt(e.pre.mean, 1)} / ${fmt(e.infer.mean, 1)} / ${fmt(e.post.mean, 1)}</td>
      <td>${i === 0 ? fmt(r.sys.cpu, 0) + '%' : ''}</td><td>${i === 0 ? fmt(r.sys.proc_cpu / 100, 2) : ''}</td>
      <td>${i === 0 ? fmt(r.sys.temp_max, 1) : ''}</td>
      <td>${i === 0 && ag && ag.frames ? fmt(ag.agree_pct, 0) + '% · IoU ' + fmt(ag.mean_iou, 2) : ''}</td></tr>`);
  }));
  tb.innerHTML = rows.join('') || '<tr><td colspan="10" style="text-align:center">กด "เริ่มวัดผล" เพื่อวัดแบบแยกทีละฝั่ง</td></tr>';
}

// ---------------------------------------------------------------- charts
function ctx2d(cv) {
  const dpr = window.devicePixelRatio || 1, w = cv.clientWidth, h = cv.height / (cv._dpr || 1);
  if (!cv._h) cv._h = cv.height;
  const H = cv._h;
  if (cv.width !== Math.round(w * dpr) || cv._dpr !== dpr) {
    cv.width = Math.round(w * dpr); cv.height = Math.round(H * dpr); cv._dpr = dpr; cv.style.height = H + 'px';
  }
  const g = cv.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, H);
  g.font = '11px ' + MONO;
  return [g, w, H];
}

function niceMax(v) {
  if (!(v > 0)) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v))), m = v / p;
  return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p;
}

// series: [{key, color, label, axis: 'l'|'r'}]; rows: hist
function drawLines(cv, rows, series, opt = {}) {
  const [g, W, H] = ctx2d(cv);
  const L = 40, R = opt.right ? 40 : 12, T = 10, B = 22, pw = W - L - R, ph = H - T - B;
  if (rows.length < 2) { g.fillStyle = COL.axis; g.fillText('รอข้อมูล…', L + 8, T + 20); return; }
  const t0 = rows[0].t, t1 = rows[rows.length - 1].t, span = Math.max(t1 - t0, 1);
  const vals = ax => series.filter(s => (s.axis || 'l') === ax).flatMap(s => rows.map(r => r[s.key]).filter(v => v != null));
  const lmax = opt.lmax || niceMax(Math.max(1e-9, ...vals('l')) * 1.1);
  const rr = opt.right ? vals('r') : [];
  const rmin = opt.rmin != null ? opt.rmin : 0, rmax = opt.right ? (opt.rmax || niceMax(Math.max(1, ...rr) * 1.05)) : 1;
  const X = t => L + (t - t0) / span * pw;
  const Y = (v, ax) => ax === 'r' ? T + ph - (v - rmin) / (rmax - rmin) * ph : T + ph - v / lmax * ph;
  g.strokeStyle = COL.grid; g.fillStyle = COL.axis; g.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const y = T + ph * i / 4;
    g.beginPath(); g.moveTo(L, y); g.lineTo(L + pw, y); g.stroke();
    g.textAlign = 'right'; g.fillText(+(lmax * (1 - i / 4)).toPrecision(3), L - 6, y + 4);
    if (opt.right) { g.textAlign = 'left'; g.fillText(+(rmax - (rmax - rmin) * i / 4).toPrecision(3), L + pw + 6, y + 4); }
  }
  g.textAlign = 'center';
  for (let i = 0; i <= 4; i++) {
    const s = -(span * (1 - i / 4));
    g.fillText(i === 4 ? 'ตอนนี้' : `${Math.round(s)} s`, L + pw * i / 4, H - 6);
  }
  g.strokeStyle = COL.ink2; g.lineWidth = 1; g.beginPath(); g.moveTo(L, T + ph + .5); g.lineTo(L + pw, T + ph + .5); g.stroke();
  series.forEach(s => {
    g.strokeStyle = s.color; g.lineWidth = s.width || 1.5; g.setLineDash(s.dash || []); g.beginPath();
    let pen = false;
    rows.forEach(r => {
      const v = r[s.key];
      if (v == null) { pen = false; return; }
      const x = X(r.t), y = Y(Math.min(v, s.axis === 'r' ? rmax : lmax), s.axis || 'l');
      pen ? g.lineTo(x, y) : g.moveTo(x, y); pen = true;
    });
    g.stroke(); g.setLineDash([]);
    const lastv = [...rows].reverse().find(r => r[s.key] != null);
    if (lastv && s.label) {
      g.fillStyle = s.color; g.textAlign = 'right';
      g.fillText(`${s.label} ${fmt(lastv[s.key], 1)}`, L + pw - 4, Y(Math.min(lastv[s.key], s.axis === 'r' ? rmax : lmax), s.axis || 'l') - 6);
    }
  });
}

function drawBreak(cv, E) {
  const [g, W, H] = ctx2d(cv);
  const ks = KEYS.filter(k => E[k] && E[k].total.mean);
  if (!ks.length) { g.fillStyle = COL.axis; g.fillText('รอข้อมูล…', 8, 20); return; }
  const L = 56, R = 76, pw = W - L - R;
  const max = Math.max(...ks.map(k => E[k].total.mean));
  const bh = 34, gap = 26, y0 = 20;
  ks.forEach((k, i) => {
    const e = E[k], y = y0 + i * (bh + gap);
    g.fillStyle = COL[k]; g.font = '700 13px ' + MONO; g.textAlign = 'left';
    g.fillText((k === 'bpu' ? 'A ' : 'B ') + k.toUpperCase(), 0, y + bh / 2 + 5);
    let x = L;
    [['pre', e.pre.mean], ['infer', e.infer.mean], ['post', e.post.mean]].forEach(([n, v]) => {
      const w = Math.max(0, (v || 0) / max * pw);
      g.fillStyle = COL[n]; g.fillRect(x, y, w, bh);
      if (w > 44) { g.fillStyle = n === 'pre' ? COL.bpu : COL.paper; g.font = '11px ' + MONO; g.textAlign = 'center'; g.fillText(fmt(v, 1), x + w / 2, y + bh / 2 + 4); }
      x += w;
    });
    g.fillStyle = COL[k]; g.font = '600 12px ' + MONO; g.textAlign = 'left';
    g.fillText(fmt(e.total.mean, 1) + ' ms', x + 6, y + bh / 2 + 4);
  });
  g.font = '11px ' + MONO;
}

function drawHistory() {
  drawLines($('#ch-fps'), hist, [{ key: 'cam_fps', color: COL.axis, label: 'กล้อง', dash: [2, 3], width: 1 },
    { key: 'bpu_fps', color: COL.bpu, label: 'A' }, { key: 'cpu_fps', color: COL.cpu, label: 'B' }]);
  drawLines($('#ch-lat'), hist, [{ key: 'bpu_ms', color: COL.bpu, label: 'A' }, { key: 'cpu_ms', color: COL.cpu, label: 'B' }]);
  drawLines($('#ch-sys'), hist, [{ key: 'cpu', color: COL.ink2, label: 'CPU %' }, { key: 'temp', color: COL.hot, label: '°C', axis: 'r', dash: [5, 3] }],
    { lmax: 100, right: true, rmin: 30, rmax: 100 });
}

// ---------------------------------------------------------------- loop
function setConn(ok) {
  connected = ok;
  const c = $('#chip-conn');
  c.classList.toggle('ok', ok); c.classList.toggle('bad', !ok);
  $('span', c).textContent = ok ? 'เชื่อมต่อแล้ว' : 'ขาดการเชื่อมต่อ';
}
async function tick() {
  try { render(await api('/api/stats')); setConn(true); } catch (e) { setConn(false); }
}
async function tickHist() {
  try { hist = await api('/api/history'); drawHistory(); } catch (e) { /* ignore */ }
}
tick(); tickHist();
setInterval(tick, 1000);
setInterval(tickHist, 2000);
window.addEventListener('resize', () => { drawHistory(); if (last) drawBreak($('#ch-break'), last.engines); });
