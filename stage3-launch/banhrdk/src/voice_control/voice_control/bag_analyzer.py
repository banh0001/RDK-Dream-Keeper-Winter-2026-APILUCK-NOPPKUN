# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""วิเคราะห์ไฟล์ rosbag2 (mcap / sqlite3) สำหรับหน้า Data Analyzer

- หา bag ในโฟลเดอร์ที่กำหนด (เช่น ~/bags ที่อัดใหม่ และ ~/rosbag_data ของเดิม: อ่านอย่างเดียว)
- แตกทุกฟิลด์ตัวเลขของ topic เป็นอนุกรมเวลา (numpy) + ฟิลด์อนุพันธ์ที่ใช้บ่อย:
    quaternion -> roll/pitch/yaw (องศา), array ยาว -> len/min/max/mean, JointState -> ตามชื่อ joint,
    TF -> ตาม child_frame_id, header.stamp -> วินาที
- cache ผลลัพธ์ทั้งในหน่วยความจำและบนดิสก์ (~/.cache/voice_control/analyzer) เปิดครั้งต่อไปทันที
- ข้อมูลใหญ่ (ภาพ, ไลดาร์, แผนที่, ข้อความเต็ม) อ่านเฉพาะเวลาที่ต้องการด้วย seek
- export: CSV (แยก topic หรือรวมแกนเวลาเดียว), MATLAB .mat, JSON
"""
import csv
import hashlib
import io
import json
import math
import os
import re
import threading
import time
import zipfile
from collections import OrderedDict

import numpy as np

NUMERIC = {'bool', 'boolean', 'byte', 'octet', 'char', 'float', 'double', 'float32', 'float64',
           'int8', 'uint8', 'int16', 'uint16', 'int32', 'uint32', 'int64', 'uint64'}
ARRAY_EXPAND = 16          # array ตัวเลขยาวไม่เกินนี้ -> แตกทุกช่อง; ยาวกว่า -> len/min/max/mean
MSG_SEQ_EXPAND = 12        # sequence ของ message แตกไม่เกินกี่ตัว (ถ้าไม่มี key)
MAX_COLUMNS = 3000
EVENT_TYPES = {'std_msgs/msg/String', 'rcl_interfaces/msg/Log'}
IMAGE_TYPES = {'sensor_msgs/msg/CompressedImage', 'sensor_msgs/msg/Image'}
LOG_LEVEL = {10: 'DEBUG', 20: 'INFO', 30: 'WARN', 40: 'ERROR', 50: 'FATAL'}


# --------------------------------------------------------------------------- หา bag
def _bag_dirs(root, max_depth=5):
    root = os.path.expanduser(root)
    if not os.path.isdir(root):
        return
    base_depth = root.rstrip(os.sep).count(os.sep)
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if not x.startswith('.'))
        if d.count(os.sep) - base_depth >= max_depth:
            dirs[:] = []
        if 'metadata.yaml' in files:
            yield d
            dirs[:] = []                    # ข้างในเป็นไฟล์ของ bag นี้
            continue
        for f in sorted(files):            # mcap เดี่ยวที่ไม่มี metadata.yaml
            if f.endswith('.mcap'):
                yield os.path.join(d, f)


def _dir_size(path):
    if os.path.isfile(path):
        return os.path.getsize(path)
    total = 0
    for d, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(d, f))
            except OSError:
                pass
    return total


def _mtime(path):
    if os.path.isfile(path):
        return os.path.getmtime(path)
    return max((os.path.getmtime(os.path.join(path, f)) for f in os.listdir(path)), default=0)


# --------------------------------------------------------------------------- แตกฟิลด์
_FIELD_CACHE = {}


def _fields_of(cls):
    f = _FIELD_CACHE.get(cls)
    if f is None:
        f = list(cls.get_fields_and_field_types().items())
        _FIELD_CACHE[cls] = f
    return f


def _seq_elem_type(t):
    m = re.match(r'^sequence<([^,>]+)(?:,\s*\d+)?>$', t)
    if m:
        return m.group(1)
    m = re.match(r'^([^\[]+)\[\d*\]$', t)
    if m:
        return m.group(1)
    return None


def _is_numeric_type(t):
    return t in NUMERIC


def _quat_euler(q):
    x, y, z, w = q.x, q.y, q.z, q.w
    roll = math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y))
    s = max(-1.0, min(1.0, 2 * (w * y - z * x)))
    pitch = math.asin(s)
    yaw = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
    return math.degrees(roll), math.degrees(pitch), math.degrees(yaw)


def flatten(msg, prefix='', out=None):
    """message -> {path: float} (เฉพาะตัวเลข + ฟิลด์อนุพันธ์)"""
    if out is None:
        out = {}
    fields = _fields_of(type(msg))
    names = {n for n, _ in fields}
    # quaternion -> มุมออยเลอร์ (องศา)
    if names == {'x', 'y', 'z', 'w'} and type(msg).__name__ == 'Quaternion':
        for n in ('x', 'y', 'z', 'w'):
            out[prefix + n] = float(getattr(msg, n))
        r, p, y = _quat_euler(msg)
        out[prefix + 'roll_deg'], out[prefix + 'pitch_deg'], out[prefix + 'yaw_deg'] = r, p, y
        return out
    # builtin_interfaces/Time, Duration -> วินาที
    if names == {'sec', 'nanosec'}:
        out[prefix.rstrip('.')] = msg.sec + msg.nanosec * 1e-9
        return out
    label_seq = None   # sequence<string> ชื่อ (JointState.name) ใช้เป็น key ของ array คู่กัน
    if 'name' in names:
        v = getattr(msg, 'name')
        if isinstance(v, (list, tuple)) and v and isinstance(v[0], str):
            label_seq = list(v)
    for name, t in fields:
        v = getattr(msg, name)
        path = prefix + name
        if _is_numeric_type(t):
            try:
                out[path] = float(v)
            except (TypeError, ValueError):
                pass
            continue
        if t in ('string', 'wstring') or t.startswith('string<') or t.startswith('sequence<string'):
            continue
        et = _seq_elem_type(t)
        if et is not None:
            if _is_numeric_type(et) or et.startswith(('float', 'double', 'int', 'uint')):
                n = len(v)
                if label_seq is not None and n == len(label_seq):
                    for i in range(n):
                        out[f'{path}[{label_seq[i]}]'] = float(v[i])
                elif n <= ARRAY_EXPAND:
                    for i in range(n):
                        out[f'{path}[{i}]'] = float(v[i])
                else:
                    a = np.asarray(v, dtype=np.float64)
                    fin = a[np.isfinite(a)]
                    out[f'{path}.len'] = float(n)
                    out[f'{path}.valid'] = float(fin.size)
                    if fin.size:
                        out[f'{path}.min'] = float(fin.min())
                        out[f'{path}.max'] = float(fin.max())
                        out[f'{path}.mean'] = float(fin.mean())
                continue
            # sequence ของ message
            out[f'{path}.len'] = float(len(v))
            for i, el in enumerate(v):
                key = None
                if hasattr(el, 'child_frame_id') and el.child_frame_id:
                    key = el.child_frame_id
                elif hasattr(el, 'name') and isinstance(getattr(el, 'name'), str) and el.name:
                    key = el.name
                if key is None:
                    if i >= MSG_SEQ_EXPAND:
                        break
                    key = str(i)
                flatten(el, f'{path}[{key}].', out)
            continue
        if hasattr(v, 'get_fields_and_field_types'):
            flatten(v, path + '.', out)
    return out


def _clean(o, max_list=64):
    """message -> JSON ได้ (ย่อ array ยาว)"""
    if hasattr(o, 'get_fields_and_field_types'):
        return OrderedDict((n, _clean(getattr(o, n), max_list)) for n, _ in _fields_of(type(o)))
    if isinstance(o, (bytes, bytearray)):
        return f'<{len(o)} bytes>'
    if isinstance(o, np.ndarray):
        o = o.tolist()
    if isinstance(o, (list, tuple)) or type(o).__name__ == 'array':
        lst = list(o)
        if len(lst) > max_list:
            head = [_clean(x, max_list) for x in lst[:max_list]]
            return {'__len__': len(lst), 'head': head}
        return [_clean(x, max_list) for x in lst]
    if isinstance(o, float):
        return o if math.isfinite(o) else str(o)
    return o


# --------------------------------------------------------------------------- bag
class Bag:
    def __init__(self, bag_id, path, root_label, writable):
        self.id = bag_id
        self.path = path
        self.root_label = root_label
        self.writable = writable
        self._meta = None
        self._lock = threading.Lock()

    def _reader(self, topics=None):
        import rosbag2_py
        r = rosbag2_py.SequentialReader()
        r.open(rosbag2_py.StorageOptions(uri=self.path, storage_id=''), rosbag2_py.ConverterOptions('', ''))
        if topics:
            r.set_filter(rosbag2_py.StorageFilter(topics=list(topics)))
        return r

    def meta(self):
        with self._lock:
            if self._meta is not None:
                return self._meta
            r = self._reader()
            md = r.get_metadata()
            types = {t.name: t.type for t in r.get_all_topics_and_types()}
            start = md.starting_time.nanoseconds
            dur = md.duration.nanoseconds
            topics = []
            for tm in md.topics_with_message_count:
                n = tm.message_count
                topics.append({'name': tm.topic_metadata.name, 'type': types.get(tm.topic_metadata.name, tm.topic_metadata.type),
                               'count': n, 'hz': round(n / (dur / 1e9), 2) if dur > 0 else 0.0})
            topics.sort(key=lambda x: x['name'])
            self._meta = {'id': self.id, 'name': os.path.basename(self.path.rstrip('/')),
                          'path': self.path, 'root': self.root_label, 'writable': self.writable,
                          'start': start / 1e9, 'duration': dur / 1e9,
                          'messages': sum(t['count'] for t in topics), 'storage': md.storage_identifier,
                          'size_mb': round(_dir_size(self.path) / 1e6, 1), 'topics': topics}
            return self._meta

    def topic_type(self, topic):
        for t in self.meta()['topics']:
            if t['name'] == topic:
                return t['type']
        raise KeyError(f'ไม่มี topic {topic}')

    def cache_key(self):
        st = f'{os.path.realpath(self.path)}|{_dir_size(self.path)}|{_mtime(self.path)}'
        return hashlib.sha1(st.encode()).hexdigest()[:16]

    # ---------------- อ่านข้อความที่เวลา t ----------------
    def message_at(self, topic, t_rel, before=True):
        """ข้อความแรกที่เวลา >= t (หรือก่อนหน้าที่ใกล้สุดถ้า before) -> (t_rel, msg)"""
        from rclpy.serialization import deserialize_message
        from rosidl_runtime_py.utilities import get_message
        m = self.meta()
        cls = get_message(self.topic_type(topic))
        t_ns = int((m['start'] + max(0.0, t_rel)) * 1e9)
        # ย้อนไปนิดหน่อยเพื่อหาข้อความก่อนหน้า t (topic ที่มีความถี่ต่ำ)
        hz = next((x['hz'] for x in m['topics'] if x['name'] == topic), 1.0) or 1.0
        back = int(min(30.0, max(0.5, 3.0 / hz)) * 1e9) if before else 0
        r = self._reader([topic])
        r.seek(max(int(m['start'] * 1e9), t_ns - back))
        best = None
        while r.has_next():
            _tp, data, ts = r.read_next()
            if ts <= t_ns or best is None:
                best = (ts, data)
            if ts >= t_ns:
                break
        if best is None:
            return None, None
        return best[0] / 1e9 - m['start'], deserialize_message(best[1], cls)

    def iter_topic(self, topic):
        from rclpy.serialization import deserialize_message
        from rosidl_runtime_py.utilities import get_message
        cls = get_message(self.topic_type(topic))
        start = self.meta()['start']
        r = self._reader([topic])
        while r.has_next():
            _tp, data, ts = r.read_next()
            yield ts / 1e9 - start, deserialize_message(data, cls)


# --------------------------------------------------------------------------- series + cache
class Series:
    """อนุกรมเวลาของ topic เดียว: t (วินาทีจากเริ่ม bag) + คอลัมน์ตัวเลข หรือ events (ข้อความ)"""

    def __init__(self, t, cols, events=None):
        self.t = t
        self.cols = cols
        self.events = events or []

    @property
    def nbytes(self):
        return self.t.nbytes + sum(a.nbytes for a in self.cols.values())

    def field_info(self):
        out = []
        for k, a in self.cols.items():
            fin = a[np.isfinite(a)]
            out.append({'path': k, 'n': int(fin.size),
                        'min': float(fin.min()) if fin.size else None,
                        'max': float(fin.max()) if fin.size else None,
                        'mean': float(fin.mean()) if fin.size else None,
                        'const': bool(fin.size and fin.min() == fin.max())})
        return out


def build_series(bag, topic, progress=None):
    ttype = bag.topic_type(topic)
    ts, rows, events = [], {}, []
    n = 0
    for t, msg in bag.iter_topic(topic):
        if ttype == 'std_msgs/msg/String':
            events.append({'t': t, 'text': msg.data})
        elif ttype == 'rcl_interfaces/msg/Log':
            events.append({'t': t, 'text': msg.msg, 'level': LOG_LEVEL.get(msg.level, str(msg.level)),
                           'name': msg.name})
        if ttype in IMAGE_TYPES:
            flat = {'header.stamp': msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9}
            if ttype == 'sensor_msgs/msg/Image':
                flat['width'], flat['height'] = float(msg.width), float(msg.height)
            flat['bytes'] = float(len(msg.data))
        else:
            flat = flatten(msg)
        for k in flat:
            if k not in rows:
                if len(rows) >= MAX_COLUMNS:
                    continue
                rows[k] = [math.nan] * n
        for k, col in rows.items():
            col.append(flat.get(k, math.nan))
        ts.append(t)
        n += 1
        if progress and n % 2000 == 0:
            progress(n)
    cols = OrderedDict((k, np.asarray(v, dtype=np.float64)) for k, v in sorted(rows.items()))
    return Series(np.asarray(ts, dtype=np.float64), cols, events)


def decimate(t, ys, n_out):
    """min/max ต่อช่อง (เก็บยอดแหลมไว้) ให้เหลือราว n_out จุดต่อเส้น"""
    if t.size <= n_out:
        return t, ys
    buckets = max(1, n_out // 2)
    edges = np.linspace(0, t.size, buckets + 1).astype(int)
    idx = []
    for i in range(buckets):
        a, b = edges[i], edges[i + 1]
        if b <= a:
            continue
        idx.append(a)
        seg_best = set()
        for y in ys:
            seg = y[a:b]
            if np.isfinite(seg).any():
                seg_best.add(a + int(np.nanargmin(seg)))
                seg_best.add(a + int(np.nanargmax(seg)))
        idx.extend(sorted(seg_best))
        idx.append(b - 1)
    idx = np.unique(np.asarray(idx, dtype=int))
    return t[idx], [y[idx] for y in ys]


class Analyzer:
    """จุดเข้าใช้งานเดียวของ web_server"""

    def __init__(self, roots, cache_dir='~/.cache/voice_control/analyzer', mem_limit_mb=600):
        # roots: [(label, path, writable)]
        self.roots = [(lab, os.path.realpath(os.path.expanduser(p)), w) for lab, p, w in roots]
        self.cache_dir = os.path.expanduser(cache_dir)
        os.makedirs(self.cache_dir, exist_ok=True)
        self.mem_limit = mem_limit_mb * 1e6
        self._bags = {}
        self._series = OrderedDict()     # (bag_id, topic) -> Series (LRU)
        self._lock = threading.Lock()
        self._building = {}

    # ---------------- bag list ----------------
    def scan(self):
        found = {}
        for label, root, writable in self.roots:
            for p in _bag_dirs(root):
                bag_id = hashlib.sha1(p.encode()).hexdigest()[:12]
                old = self._bags.get(bag_id)
                found[bag_id] = old if old and old.path == p else Bag(bag_id, p, label, writable)
        self._bags = found
        return found

    def list_bags(self):
        out = []
        for b in self.scan().values():
            rel = b.path
            for _lab, root, _w in self.roots:
                if b.path.startswith(root + os.sep):
                    rel = os.path.relpath(b.path, root)
            item = {'id': b.id, 'name': os.path.basename(b.path.rstrip('/')), 'rel': rel, 'root': b.root_label,
                    'writable': b.writable, 'mtime': _mtime(b.path), 'size_mb': round(_dir_size(b.path) / 1e6, 1)}
            try:
                m = b.meta()
                item.update({'start': m['start'], 'duration': m['duration'], 'messages': m['messages'],
                             'topics': len(m['topics'])})
            except Exception as e:  # noqa: BLE001  (bag เสีย/กำลังอัดอยู่)
                item['error'] = str(e)[:200]
            out.append(item)
        out.sort(key=lambda x: x.get('mtime', 0), reverse=True)
        return out

    def bag(self, bag_id):
        b = self._bags.get(bag_id) or self.scan().get(bag_id)
        if b is None:
            raise KeyError('ไม่พบ bag')
        return b

    def forget(self, bag_id):
        with self._lock:
            for k in [k for k in self._series if k[0] == bag_id]:
                self._series.pop(k)
        self._bags.pop(bag_id, None)

    # ---------------- series ----------------
    def _disk_path(self, bag, topic):
        safe = re.sub(r'[^A-Za-z0-9_.-]', '_', topic.strip('/')) or 'root'
        return os.path.join(self.cache_dir, bag.cache_key(), safe + '.npz')

    def series(self, bag_id, topic):
        key = (bag_id, topic)
        with self._lock:
            s = self._series.get(key)
            if s is not None:
                self._series.move_to_end(key)
                return s
            ev = self._building.get(key)
            if ev is None:
                ev = threading.Event()
                self._building[key] = ev
                owner = True
            else:
                owner = False
        if not owner:
            ev.wait(600)
            with self._lock:
                s = self._series.get(key)
            if s is not None:
                return s
        try:
            bag = self.bag(bag_id)
            path = self._disk_path(bag, topic)
            s = None
            if os.path.exists(path):
                try:
                    z = np.load(path, allow_pickle=False)
                    names = json.loads(str(z['__names__']))
                    events = json.loads(str(z['__events__']))
                    s = Series(z['__t__'], OrderedDict((n, z[f'c{i}']) for i, n in enumerate(names)), events)
                except Exception:  # noqa: BLE001  cache เสีย -> สร้างใหม่
                    s = None
            if s is None:
                s = build_series(bag, topic)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                tmp = path + '.tmp.npz'
                np.savez(tmp, __t__=s.t, __names__=json.dumps(list(s.cols)),
                         __events__=json.dumps(s.events, ensure_ascii=False),
                         **{f'c{i}': a for i, a in enumerate(s.cols.values())})
                os.replace(tmp, path)
            with self._lock:
                self._series[key] = s
                total = sum(x.nbytes for x in self._series.values())
                while total > self.mem_limit and len(self._series) > 1:
                    _k, old = self._series.popitem(last=False)
                    total -= old.nbytes
            return s
        finally:
            if owner:
                with self._lock:
                    self._building.pop(key, None)
                ev.set()

    def fields(self, bag_id, topic):
        b = self.bag(bag_id)
        ttype = b.topic_type(topic)
        s = self.series(bag_id, topic)
        kind = ('events' if ttype in EVENT_TYPES else 'image' if ttype in IMAGE_TYPES
                else 'scan' if ttype == 'sensor_msgs/msg/LaserScan'
                else 'map' if ttype == 'nav_msgs/msg/OccupancyGrid'
                else 'path' if ttype == 'nav_msgs/msg/Path' else 'numeric')
        return {'topic': topic, 'type': ttype, 'kind': kind, 'count': int(s.t.size),
                'fields': s.field_info(), 'events': len(s.events)}

    def series_data(self, bag_id, specs, t0=None, t1=None, n_out=2000):
        """specs: [(topic, [fields])] -> [{topic, t, fields: {path: [...]}}]"""
        out = []
        for topic, paths in specs:
            s = self.series(bag_id, topic)
            mask = np.ones(s.t.size, bool)
            if t0 is not None:
                mask &= s.t >= t0
            if t1 is not None:
                mask &= s.t <= t1
            t = s.t[mask]
            ys = [s.cols[p][mask] if p in s.cols else np.full(t.size, np.nan) for p in paths]
            td, yd = decimate(t, ys, n_out)
            out.append({'topic': topic, 'n_total': int(t.size), 't': _js(td),
                        'fields': {p: _js(y) for p, y in zip(paths, yd)}})
        return out

    def events(self, bag_id, topic):
        return self.series(bag_id, topic).events

    # ---------------- ข้อความที่เวลา t ----------------
    def message(self, bag_id, topic, t):
        tt, msg = self.bag(bag_id).message_at(topic, t)
        if msg is None:
            return None
        return {'t': tt, 'type': self.bag(bag_id).topic_type(topic), 'msg': _clean(msg)}

    def scan_at(self, bag_id, topic, t):
        tt, m = self.bag(bag_id).message_at(topic, t)
        if m is None:
            return None
        r = np.asarray(m.ranges, dtype=np.float32)
        return {'t': tt, 'frame': m.header.frame_id, 'angle_min': m.angle_min, 'angle_increment': m.angle_increment,
                'range_min': m.range_min, 'range_max': m.range_max,
                'ranges': [round(float(x), 3) if math.isfinite(x) else None for x in r]}

    def image_at(self, bag_id, topic, t, quality=80):
        tt, m = self.bag(bag_id).message_at(topic, t)
        if m is None:
            return None, None
        if hasattr(m, 'format'):                 # CompressedImage
            data = bytes(m.data)
            if 'png' in m.format.lower():
                return tt, ('image/png', data)
            return tt, ('image/jpeg', data)
        import cv2                               # sensor_msgs/Image -> JPEG
        enc = m.encoding.lower()
        buf = np.frombuffer(bytes(m.data), dtype=np.uint16 if '16' in enc else np.uint8)
        ch = 3 if enc in ('rgb8', 'bgr8') else 4 if enc in ('rgba8', 'bgra8') else 1
        img = buf.reshape(m.height, m.step // (buf.itemsize * ch) if ch else m.width, ch)[:, :m.width]
        if enc.startswith('rgb'):
            img = cv2.cvtColor(img, cv2.COLOR_RGB2BGR if ch == 3 else cv2.COLOR_RGBA2BGR)
        if img.dtype == np.uint16 or enc in ('16uc1', 'mono16', '32fc1'):   # depth -> สีเทาปรับช่วง
            f = img.astype(np.float32)
            fin = f[np.isfinite(f) & (f > 0)]
            hi = float(np.percentile(fin, 99)) if fin.size else 1.0
            img = cv2.applyColorMap(np.clip(f / max(hi, 1e-6) * 255, 0, 255).astype(np.uint8), cv2.COLORMAP_TURBO)
        ok, jpg = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, quality])
        return tt, ('image/jpeg', jpg.tobytes())

    def map_at(self, bag_id, topic, t):
        """OccupancyGrid -> PNG (เทา/ขาว/ดำ) + ข้อมูลตำแหน่ง"""
        import cv2
        tt, m = self.bag(bag_id).message_at(topic, t)
        if m is None:
            return None
        w, h = m.info.width, m.info.height
        d = np.asarray(m.data, dtype=np.int16).reshape(h, w)
        img = np.full((h, w), 128, np.uint8)
        known = d >= 0
        img[known] = (255 - np.clip(d[known], 0, 100) * 2.55).astype(np.uint8)
        img = np.flipud(img)                    # แถวแรกของ grid = y ต่ำสุด
        ok, png = cv2.imencode('.png', img)
        o = m.info.origin
        _r, _p, yaw = _quat_euler(o.orientation)
        return {'t': tt, 'width': w, 'height': h, 'resolution': m.info.resolution,
                'origin': [o.position.x, o.position.y, yaw], 'frame': m.header.frame_id,
                'png': png.tobytes()}

    def path_at(self, bag_id, topic, t):
        tt, m = self.bag(bag_id).message_at(topic, t)
        if m is None:
            return None
        return {'t': tt, 'frame': m.header.frame_id,
                'xy': [[round(p.pose.position.x, 3), round(p.pose.position.y, 3)] for p in m.poses]}

    # ---------------- export ----------------
    def export(self, bag_id, specs, fmt='csv', t0=None, t1=None, merged=False, rate=None):
        """specs: [(topic, [fields] or [] = ทุกฟิลด์)] -> (filename, content_type, bytes)"""
        b = self.bag(bag_id)
        name = re.sub(r'[^A-Za-z0-9ก-๙_.-]', '_', os.path.basename(b.path.rstrip('/')))
        tables = []        # [(topic, t, {path: arr}, events)]
        for topic, paths in specs:
            s = self.series(bag_id, topic)
            mask = np.ones(s.t.size, bool)
            if t0 is not None:
                mask &= s.t >= t0
            if t1 is not None:
                mask &= s.t <= t1
            cols = OrderedDict((p, s.cols[p][mask]) for p in (paths or list(s.cols)) if p in s.cols)
            evs = [e for e in s.events if (t0 is None or e['t'] >= t0) and (t1 is None or e['t'] <= t1)]
            tables.append((topic, s.t[mask], cols, evs))
        start = b.meta()['start']
        if merged:
            t_all, merged_cols = _merge(tables, rate)
            tables = [('merged', t_all, merged_cols, [])]

        if fmt == 'mat':
            from scipy.io import savemat
            data = {'bag_name': name, 'bag_start_unix': start}
            used = set()
            for topic, t, cols, evs in tables:
                st = {'t': t, 't_unix': t + start}
                for p, a in cols.items():
                    st[_mat_name(p, set(st))] = a
                if evs:
                    st['event_t'] = np.asarray([e['t'] for e in evs])
                    st['event_text'] = np.asarray([e['text'] for e in evs], dtype=object)
                key = _mat_name(topic, used)
                used.add(key)
                data[key] = st
            buf = io.BytesIO()
            savemat(buf, data, long_field_names=True, do_compression=True)
            return f'{name}.mat', 'application/x-matlab-data', buf.getvalue()
        if fmt == 'json':
            obj = {'bag': name, 'start_unix': start, 'topics': [
                {'topic': tp, 't': _js(t), 'fields': {p: _js(a) for p, a in c.items()}, 'events': e}
                for tp, t, c, e in tables]}
            return f'{name}.json', 'application/json', json.dumps(obj, ensure_ascii=False).encode()
        # CSV: 1 topic = ไฟล์เดียว, หลาย topic = zip; มี BOM ให้ Excel อ่านภาษาไทยถูก
        files = []
        for topic, t, cols, evs in tables:
            sio = io.StringIO()
            w = csv.writer(sio)
            if evs and not cols:
                w.writerow(['t', 't_unix', 'text', 'level'])
                for e in evs:
                    w.writerow([f'{e["t"]:.6f}', f'{e["t"] + start:.6f}', e['text'], e.get('level', '')])
            else:
                w.writerow(['t', 't_unix'] + list(cols))
                arrs = list(cols.values())
                for i in range(t.size):
                    w.writerow([f'{t[i]:.6f}', f'{t[i] + start:.6f}'] +
                               ['' if not np.isfinite(a[i]) else f'{a[i]:.9g}' for a in arrs])
            fname = re.sub(r'[^A-Za-z0-9_.-]', '_', topic.strip('/')) or 'data'
            files.append((f'{fname}.csv', ('﻿' + sio.getvalue()).encode('utf-8')))
        if len(files) == 1:
            return f'{name}_{files[0][0]}', 'text/csv; charset=utf-8', files[0][1]
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
            for fn, data in files:
                z.writestr(fn, data)
        return f'{name}_csv.zip', 'application/zip', buf.getvalue()


def _merge(tables, rate):
    """รวมหลาย topic บนแกนเวลาเดียว (interpolate เชิงเส้น) rate=None -> ใช้จุดเวลาทั้งหมดรวมกัน"""
    ts = [t for _tp, t, _c, _e in tables if t.size]
    if not ts:
        return np.zeros(0), OrderedDict()
    lo, hi = min(t[0] for t in ts), max(t[-1] for t in ts)
    if rate:
        t_all = np.arange(lo, hi + 1e-9, 1.0 / float(rate))
    else:
        t_all = np.unique(np.concatenate(ts))
    cols = OrderedDict()
    for topic, t, c, _e in tables:
        for p, a in c.items():
            ok = np.isfinite(a)
            key = f'{topic}/{p}'
            if ok.sum() >= 2:
                y = np.interp(t_all, t[ok], a[ok], left=np.nan, right=np.nan)
            else:
                y = np.full(t_all.size, np.nan)
            cols[key] = y
    return t_all, cols


def _mat_name(s, used):
    n = re.sub(r'[^A-Za-z0-9_]', '_', s.strip('/')).strip('_') or 'x'
    n = re.sub(r'_+', '_', n)
    if not n[0].isalpha():
        n = 'v_' + n
    n = n[:60]
    base, i = n, 2
    while n in used:
        n = f'{base[:56]}_{i}'
        i += 1
    return n


def _js(a):
    """numpy -> list ที่ JSON ได้ (NaN -> None, ตัดทศนิยมให้ไฟล์เล็ก)"""
    a = np.asarray(a, dtype=np.float64)
    out = np.round(a, 6).tolist()
    if not np.isfinite(a).all():
        out = [x if x == x and x not in (math.inf, -math.inf) else None for x in out]
    return out


# --------------------------------------------------------------------------- อัด bag
class Recorder:
    """ros2 bag record (mcap) เป็น process แยก หยุดด้วย SIGINT ให้ metadata ปิดไฟล์ครบ"""

    def __init__(self, out_dir='~/bags'):
        self.out_dir = os.path.expanduser(out_dir)
        os.makedirs(self.out_dir, exist_ok=True)
        self.proc = None
        self.info = None
        self._log = None

    def status(self):
        if self.proc is not None and self.proc.poll() is not None:
            code = self.proc.returncode
            self.proc = None
            if self.info:
                self.info['active'] = False
                self.info['exit'] = code
        if not self.info:
            return {'active': False}
        st = dict(self.info)
        if st.get('active'):
            # ros2 bag record ใช้เวลาเริ่ม ~3 วินาที: บอกหน้าเว็บว่าเริ่มอัดจริงแล้วหรือยัง (จาก log)
            if not self.info.get('recording'):
                try:
                    with open(self._log_path, 'rb') as f:
                        log = f.read().decode(errors='ignore')
                    subs = set(re.findall(r"Subscribed to topic '([^']+)'", log))
                    want = self.info.get('topics')
                    if isinstance(want, list) and want:
                        ready = set(want) <= subs           # ระบุ topic: ต้อง subscribe ครบ
                    else:                                    # ทุก topic: ไม่มี topic ใหม่เพิ่ม 1.5 วินาที
                        if len(subs) != self.info.get('_nsubs'):
                            self.info['_nsubs'], self.info['_tsubs'] = len(subs), time.time()
                        ready = bool(subs) and time.time() - self.info['_tsubs'] > 1.5
                    if ready:
                        self.info['recording'] = True
                        self.info['t_rec'] = time.time()
                except OSError:
                    pass
            st = {k: v for k, v in self.info.items() if not k.startswith('_')}
            st['elapsed'] = round(time.time() - st.get('t_rec', st['t_start']), 1) if st.get('recording') else 0.0
            st['size_mb'] = round(_dir_size(st['path']) / 1e6, 2) if os.path.exists(st['path']) else 0.0
        return st

    def start(self, name='', topics=None, exclude_images=False, max_duration=0):
        import subprocess
        if self.proc is not None and self.proc.poll() is None:
            raise RuntimeError('กำลังอัดอยู่แล้ว')
        stamp = time.strftime('%Y%m%d_%H%M%S')
        safe = re.sub(r'[^A-Za-z0-9ก-๙_.-]', '_', name.strip())[:60]
        path = os.path.join(self.out_dir, f'{stamp}_{safe}' if safe else stamp)
        cmd = ['/usr/bin/python3', '/opt/ros/jazzy/bin/ros2', 'bag', 'record', '-s', 'mcap', '-o', path,
               '--include-hidden-topics']
        if topics:
            cmd += list(topics)
        else:
            cmd += ['-a']
            if exclude_images:
                cmd += ['--exclude-regex', '.*(image|camera|compressed|depth).*']
        if max_duration and max_duration > 0:
            cmd += ['--max-bag-duration', str(int(max_duration))]
        env = dict(os.environ)
        env['PATH'] = '/usr/bin:' + env.get('PATH', '')     # กัน python ของ PlatformIO
        # log ของ ros2 bag ลงไฟล์ (ถ้าใช้ PIPE แล้วไม่อ่าน buffer จะเต็มจนการอัดค้าง)
        log_dir = os.path.join(self.out_dir, '.logs')
        os.makedirs(log_dir, exist_ok=True)
        self._log_path = os.path.join(log_dir, os.path.basename(path) + '.log')
        self._log = open(self._log_path, 'wb')
        self.proc = subprocess.Popen(cmd, env=env, stdout=self._log, stderr=subprocess.STDOUT,
                                     start_new_session=True)
        self.info = {'active': True, 'name': os.path.basename(path), 'path': path, 't_start': time.time(),
                     'topics': list(topics) if topics else 'all', 'cmd': ' '.join(cmd[2:])}
        return self.status()

    def stop(self, timeout=15.0):
        import signal
        if self.proc is None or self.proc.poll() is not None:
            return self.status()
        try:
            os.killpg(self.proc.pid, signal.SIGINT)
            self.proc.wait(timeout)
        except Exception:  # noqa: BLE001
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
                self.proc.wait(5)
            except Exception:  # noqa: BLE001
                pass
        err = b''
        try:
            self._log.close()
            with open(self._log_path, 'rb') as f:
                err = f.read()[-2000:]
        except Exception:  # noqa: BLE001
            pass
        st = self.status()
        st['active'] = False
        if self.info:
            self.info['active'] = False
            self.info['t_stop'] = time.time()
            self.info['stderr_tail'] = err.decode(errors='ignore')[-500:]
        return dict(self.info or st)
