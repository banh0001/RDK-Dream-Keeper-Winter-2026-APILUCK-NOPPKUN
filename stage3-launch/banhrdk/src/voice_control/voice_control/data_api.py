# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Apiluck Noppkun
"""HTTP API ของหน้า Data Analyzer (/analyzer) — ลงทะเบียนกับ aiohttp app ของ web_server

GET  /api/data/bags                         รายการ bag (~/bags = อัดใหม่, ~/rosbag_data = อ่านอย่างเดียว)
GET  /api/data/bag?id=                      ข้อมูล bag + topic
GET  /api/data/fields?id=&topic=            ฟิลด์ตัวเลขของ topic (สร้าง cache ครั้งแรก)
POST /api/data/series                       {id, specs:[[topic,[fields]]], t0, t1, n} -> อนุกรมเวลา (ย่อจุดแล้ว)
GET  /api/data/events?id=&topic=            ข้อความ String / rosout
GET  /api/data/msg?id=&topic=&t=            ข้อความเต็ม ณ เวลา t
GET  /api/data/scan?id=&topic=&t=           LaserScan ณ เวลา t
GET  /api/data/image?id=&topic=&t=          ภาพ (JPEG/PNG) ณ เวลา t
GET  /api/data/map?id=&topic=&t=            OccupancyGrid ณ เวลา t (JSON + PNG base64)
GET  /api/data/path?id=&topic=&t=           nav_msgs/Path ณ เวลา t
POST /api/data/export                       {id, specs, fmt: csv|mat|json, t0, t1, merged, rate} -> ไฟล์
GET  /api/data/download?id=                 bag ทั้งโฟลเดอร์เป็น zip
POST /api/data/delete                       {id} ลบได้เฉพาะ bag ใน ~/bags
GET  /api/data/record                       สถานะการอัด
POST /api/data/record/start                 {name, topics[], exclude_images, max_duration}
POST /api/data/record/stop
"""
import asyncio
import base64
import os
import shutil
import zipfile
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

from aiohttp import web

from .bag_analyzer import Analyzer, Recorder


class DataApi:
    def __init__(self, node, record_dir='~/bags', readonly_dirs=('~/rosbag_data',)):
        roots = [('บันทึกใหม่', record_dir, True)] + [(os.path.basename(os.path.expanduser(d).rstrip('/')) or d, d, False)
                                                       for d in readonly_dirs]
        self.node = node
        self.analyzer = Analyzer(roots)
        self.recorder = Recorder(record_dir)
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix='analyzer')

    def register(self, app):
        r = app.router
        r.add_get('/api/data/bags', self.bags)
        r.add_get('/api/data/bag', self.bag)
        r.add_get('/api/data/fields', self.fields)
        r.add_post('/api/data/series', self.series)
        r.add_get('/api/data/events', self.events)
        r.add_get('/api/data/msg', self.msg)
        r.add_get('/api/data/scan', self.scan)
        r.add_get('/api/data/image', self.image)
        r.add_get('/api/data/map', self.map)
        r.add_get('/api/data/path', self.path)
        r.add_post('/api/data/export', self.export)
        r.add_get('/api/data/download', self.download)
        r.add_post('/api/data/delete', self.delete)
        r.add_get('/api/data/record', self.record_status)
        r.add_post('/api/data/record/start', self.record_start)
        r.add_post('/api/data/record/stop', self.record_stop)

    async def _run(self, fn, *args):
        return await asyncio.get_running_loop().run_in_executor(self.pool, fn, *args)

    @staticmethod
    def _err(e, status=400):
        return web.json_response({'error': str(e)}, status=status)

    @staticmethod
    def _f(q, k):
        v = q.get(k)
        return float(v) if v not in (None, '', 'null') else None

    # ------------------------------------------------------------------ bag
    async def bags(self, _req):
        try:
            return web.json_response({'bags': await self._run(self.analyzer.list_bags),
                                      'record': self.recorder.status()})
        except Exception as e:  # noqa: BLE001
            return self._err(e, 500)

    async def bag(self, req):
        try:
            return web.json_response(await self._run(lambda: self.analyzer.bag(req.query['id']).meta()))
        except Exception as e:  # noqa: BLE001
            return self._err(e)

    async def fields(self, req):
        q = req.query
        try:
            return web.json_response(await self._run(self.analyzer.fields, q['id'], q['topic']))
        except Exception as e:  # noqa: BLE001
            return self._err(e)

    async def series(self, req):
        try:
            b = await req.json()
            specs = [(s[0], list(s[1])) for s in b['specs']]
            data = await self._run(lambda: self.analyzer.series_data(
                b['id'], specs, b.get('t0'), b.get('t1'), int(b.get('n', 2000))))
            return web.json_response({'series': data})
        except Exception as e:  # noqa: BLE001
            return self._err(e)

    async def events(self, req):
        q = req.query
        try:
            return web.json_response({'events': await self._run(self.analyzer.events, q['id'], q['topic'])})
        except Exception as e:  # noqa: BLE001
            return self._err(e)

    async def msg(self, req):
        q = req.query
        try:
            return web.json_response(await self._run(self.analyzer.message, q['id'], q['topic'], self._f(q, 't') or 0.0))
        except Exception as e:  # noqa: BLE001
            return self._err(e)

    async def scan(self, req):
        q = req.query
        try:
            return web.json_response(await self._run(self.analyzer.scan_at, q['id'], q['topic'], self._f(q, 't') or 0.0))
        except Exception as e:  # noqa: BLE001
            return self._err(e)

    async def image(self, req):
        q = req.query
        try:
            tt, img = await self._run(self.analyzer.image_at, q['id'], q['topic'], self._f(q, 't') or 0.0)
            if img is None:
                return self._err('ไม่มีภาพ', 404)
            return web.Response(body=img[1], content_type=img[0],
                                headers={'X-Frame-Time': f'{tt:.6f}', 'Cache-Control': 'max-age=3600'})
        except Exception as e:  # noqa: BLE001
            return self._err(e)

    async def map(self, req):
        q = req.query
        try:
            m = await self._run(self.analyzer.map_at, q['id'], q['topic'], self._f(q, 't') or 0.0)
            if m is None:
                return self._err('ไม่มีแผนที่', 404)
            m['png'] = base64.b64encode(m['png']).decode()
            return web.json_response(m)
        except Exception as e:  # noqa: BLE001
            return self._err(e)

    async def path(self, req):
        q = req.query
        try:
            return web.json_response(await self._run(self.analyzer.path_at, q['id'], q['topic'], self._f(q, 't') or 0.0))
        except Exception as e:  # noqa: BLE001
            return self._err(e)

    # ------------------------------------------------------------------ export / ไฟล์
    async def export(self, req):
        try:
            b = await req.json()
            specs = [(s[0], list(s[1])) for s in b['specs']]
            fname, ctype, data = await self._run(lambda: self.analyzer.export(
                b['id'], specs, b.get('fmt', 'csv'), b.get('t0'), b.get('t1'),
                bool(b.get('merged')), b.get('rate')))
            return web.Response(body=data, content_type=ctype.split(';')[0], headers={
                'Content-Disposition': f"attachment; filename*=UTF-8''{quote(fname)}"})
        except Exception as e:  # noqa: BLE001
            return self._err(e)

    async def download(self, req):
        """ส่ง bag ทั้งโฟลเดอร์เป็น zip แบบ stream (ไฟล์ใหญ่ไม่ต้องโหลดเข้าหน่วยความจำ)"""
        try:
            bag = self.analyzer.bag(req.query['id'])
        except Exception as e:  # noqa: BLE001
            return self._err(e, 404)
        name = os.path.basename(bag.path.rstrip('/'))
        resp = web.StreamResponse(headers={
            'Content-Type': 'application/zip',
            'Content-Disposition': f"attachment; filename*=UTF-8''{quote(name)}.zip"})
        await resp.prepare(req)
        loop = asyncio.get_running_loop()
        q = asyncio.Queue(maxsize=8)

        class _W:
            def write(self, b):
                asyncio.run_coroutine_threadsafe(q.put(bytes(b)), loop).result()
                return len(b)

            def flush(self):
                pass

        def produce():
            try:
                with zipfile.ZipFile(_W(), 'w', zipfile.ZIP_STORED) as z:
                    files = [bag.path] if os.path.isfile(bag.path) else [
                        os.path.join(d, f) for d, _ds, fs in os.walk(bag.path) for f in fs]
                    for f in files:
                        arc = os.path.relpath(f, os.path.dirname(bag.path.rstrip('/')))
                        with open(f, 'rb') as src, z.open(arc, 'w', force_zip64=True) as dst:
                            shutil.copyfileobj(src, dst, 1 << 20)
            finally:
                asyncio.run_coroutine_threadsafe(q.put(None), loop).result()

        fut = loop.run_in_executor(self.pool, produce)
        try:
            while True:
                chunk = await q.get()
                if chunk is None:
                    break
                await resp.write(chunk)
        finally:
            await fut
        return resp

    async def delete(self, req):
        try:
            b = await req.json()
            bag = self.analyzer.bag(b['id'])
            if not bag.writable:
                return self._err('ลบได้เฉพาะ bag ที่อัดจากหน้านี้ (~/bags) — ข้อมูลเดิมใน rosbag_data ป้องกันไว้', 403)
            st = self.recorder.status()
            if st.get('active') and os.path.realpath(st['path']) == os.path.realpath(bag.path):
                return self._err('กำลังอัด bag นี้อยู่', 409)
            await self._run(shutil.rmtree if os.path.isdir(bag.path) else os.remove, bag.path)
            self.analyzer.forget(bag.id)
            return web.json_response({'ok': True})
        except Exception as e:  # noqa: BLE001
            return self._err(e)

    # ------------------------------------------------------------------ อัด
    async def record_status(self, _req):
        return web.json_response(self.recorder.status())

    async def record_start(self, req):
        try:
            b = await req.json()
            st = await self._run(lambda: self.recorder.start(
                b.get('name', ''), b.get('topics') or None, bool(b.get('exclude_images')),
                int(b.get('max_duration') or 0)))
            self.node.get_logger().info(f'เริ่มอัด bag: {st["path"]} ({st["topics"]})')
            return web.json_response(st)
        except Exception as e:  # noqa: BLE001
            return self._err(e, 409)

    async def record_stop(self, _req):
        st = await self._run(self.recorder.stop)
        self.node.get_logger().info(f'หยุดอัด bag: {st.get("path")}')
        self.analyzer.scan()
        return web.json_response(st)

    def shutdown(self):
        try:
            self.recorder.stop(5.0)
        except Exception:  # noqa: BLE001
            pass
