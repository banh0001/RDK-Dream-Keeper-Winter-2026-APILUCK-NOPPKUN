# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""อ่านทรัพยากรระบบจาก /proc และ /sys (ไม่ต้องลง psutil) — ใช้ได้ทั้งบน RDK X5 และ PC"""
import glob
import os
import time


def _read(path, default=None):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def _cpu_times():
    """-> {'cpu': (busy, total), 'cpu0': ...} จาก /proc/stat"""
    out = {}
    for line in (_read('/proc/stat', '') or '').splitlines():
        if not line.startswith('cpu'):
            break
        parts = line.split()
        v = [int(x) for x in parts[1:]]
        idle = v[3] + (v[4] if len(v) > 4 else 0)
        out[parts[0]] = (sum(v) - idle, sum(v))
    return out


def _bpu_paths():
    pats = ['/sys/devices/system/bpu/bpu*/ratio', '/sys/devices/platform/*bpu*/ratio',
            '/sys/class/devfreq/*bpu*/load']
    return sorted({p for pat in pats for p in glob.glob(pat)})


class SysMon:
    def __init__(self):
        self.prev = _cpu_times()
        self.prev_t = time.monotonic()
        self.pid = os.getpid()
        self.prev_proc = self._proc_ticks()
        self.tick = os.sysconf('SC_CLK_TCK') if hasattr(os, 'sysconf') else 100
        self.ncpu = os.cpu_count() or 1
        self.bpu = _bpu_paths()
        self.zones = []
        for z in sorted(glob.glob('/sys/class/thermal/thermal_zone*')):
            self.zones.append((_read(z + '/type', os.path.basename(z)), z + '/temp'))

    def _proc_ticks(self):
        s = _read(f'/proc/{self.pid}/stat', '')
        if not s:
            return 0
        f = s.rsplit(')', 1)[-1].split()
        return int(f[11]) + int(f[12])          # utime + stime

    def sample(self):
        now = time.monotonic()
        cur = _cpu_times()
        cores, total = [], None
        for k, (busy, tot) in cur.items():
            pb, pt = self.prev.get(k, (busy, tot))
            pct = 100.0 * (busy - pb) / (tot - pt) if tot > pt else 0.0
            if k == 'cpu':
                total = pct
            else:
                cores.append(round(pct, 1))
        self.prev = cur
        dt = max(now - self.prev_t, 1e-3)
        pt = self._proc_ticks()
        proc = 100.0 * (pt - self.prev_proc) / self.tick / dt      # 100 = เต็ม 1 คอร์
        self.prev_proc, self.prev_t = pt, now

        mem = {}
        for line in (_read('/proc/meminfo', '') or '').splitlines():
            k, _, v = line.partition(':')
            if k in ('MemTotal', 'MemAvailable'):
                mem[k] = int(v.split()[0]) / 1024.0
        rss = 0.0
        for line in (_read(f'/proc/{self.pid}/status', '') or '').splitlines():
            if line.startswith('VmRSS:'):
                rss = int(line.split()[1]) / 1024.0

        temps = {}
        for name, path in self.zones:
            v = _read(path)
            if v and v.lstrip('-').isdigit():
                temps[name] = round(int(v) / 1000.0, 1)

        freqs = []
        for i in range(self.ncpu):
            v = _read(f'/sys/devices/system/cpu/cpu{i}/cpufreq/scaling_cur_freq')
            if v and v.isdigit():
                freqs.append(int(v) // 1000)

        bpu = None
        for p in self.bpu:
            v = _read(p)
            try:
                bpu = max(bpu or 0.0, float(v.split()[0]))
            except (AttributeError, ValueError, IndexError):
                pass

        return {
            'cpu': round(total or 0.0, 1), 'cores': cores, 'ncpu': self.ncpu,
            'proc_cpu': round(proc, 1),                     # % ของ 1 คอร์ (800 = เต็ม 8 คอร์)
            'mem_used_mb': round(mem.get('MemTotal', 0) - mem.get('MemAvailable', 0)),
            'mem_total_mb': round(mem.get('MemTotal', 0)), 'rss_mb': round(rss, 1),
            'temps': temps, 'temp_max': max(temps.values()) if temps else None,
            'freq_mhz': freqs, 'bpu': bpu,
            'load': [float(x) for x in (_read('/proc/loadavg', '0 0 0') or '0 0 0').split()[:3]],
        }
