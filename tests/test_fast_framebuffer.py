import asyncio
import contextlib
import io
import unittest
from types import SimpleNamespace
from curtain_cli import framebuffer as fb
from curtain_cli.main import parser, Session, Settings

class FakeSession:
    def __init__(self):
        self.client = SimpleNamespace(connected=True)
        self.paint_active = True
        self.commands = []
    async def send_paint(self, command, label):
        self.commands.append(command)

class FastTests(unittest.IsolatedAsyncioTestCase):
    def test_parser_new_limits(self):
        p = parser(shell=True)
        a = p.parse_args('benchmark --fps 60 --packet-rate 200 --experimental-fast --palette doom --colors 8 --pattern stripes'.split())
        self.assertEqual((a.fps,a.packet_rate,a.experimental_fast,a.palette,a.pattern),(60,200,True,'doom','stripes'))
        for flag, value in (('--fps','61'),('--packet-rate','201')):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                p.parse_args(['benchmark',flag,value])
        self.assertFalse(p.parse_args(['benchmark']).experimental_fast)
    def test_fast_opt_in(self):
        with self.assertRaises(ValueError): fb.Framebuffer(FakeSession(),packet_rate=41)
        self.assertEqual(fb.Framebuffer(FakeSession(),packet_rate=200,experimental_fast=True).packet_rate,200)
        with self.assertRaises(ValueError): fb.Framebuffer(FakeSession(),packet_rate=201,experimental_fast=True)
    def test_palettes(self):
        for name in ('rainbow','gray','doom'):
            for n in (2,4,8,16):
                p=fb.fixed_palette(name,n)
                self.assertEqual(len(set(p)),n)
                self.assertEqual(p[0],fb.BLACK)
                self.assertEqual(fb.quantize_fixed([p[i%n] for i in range(256)],p),tuple(p[i%n] for i in range(256)))
        with self.assertRaises(ValueError): fb.fixed_palette('doom',32)
    def test_quantizer_is_stable(self):
        p=fb.fixed_palette('doom',8)
        pixels=[(100,70,50)]*256
        q=fb.quantize_fixed(pixels,p)
        self.assertEqual(q,fb.quantize_fixed(pixels,p))
        self.assertEqual(len(set(q)),1)
        self.assertIn(q[0],p)
        self.assertEqual(fb.quantize_fixed([fb.BLACK]*256,p),(fb.BLACK,)*256)
    def test_stress_patterns(self):
        p=fb.palette(8)
        for name in ('checkerboard','stripes','multicolor'):
            a=fb.benchmark_frame(0,p,name); b=fb.benchmark_frame(1,p,name)
            self.assertEqual(len(a),256)
            self.assertEqual(set(a),set(p))
            self.assertNotEqual(a,b)
    def test_latency_statistics(self):
        s=fb.Stats(frame_seconds=[i/1000 for i in range(1,21)])
        self.assertIn('mean 10.50',s.latency_summary())
        self.assertIn('median 10.50',s.latency_summary())
        self.assertIn('P95 19.00',s.latency_summary())
        self.assertIn('max 20.00',s.latency_summary())
        self.assertIn('No completed',fb.Stats().latency_summary())
    async def test_fixed_palette_delta(self):
        s=FakeSession(); r=fb.Framebuffer(s,packet_rate=200,experimental_fast=True,fixed_palette=fb.fixed_palette('gray',2))
        self.assertEqual(await r.draw_frame([(1,2,3)]*256),1)
        self.assertEqual(await r.draw_frame([(2,3,4)]*256),0)
        self.assertEqual(len(r.stats.frame_seconds),2)
        self.assertEqual(len(s.commands),1)
    async def test_fast_duration(self):
        r=fb.Framebuffer(FakeSession(),packet_rate=80,experimental_fast=True)
        with self.assertRaises(ValueError): await fb.render_for(r,lambda i:[fb.BLACK]*256,fps=60,seconds=11)
    async def test_high_fps_slots(self):
        r=fb.Framebuffer(FakeSession(),packet_rate=80,experimental_fast=True,delta=False)
        stats=await fb.render_for(r,lambda i:fb.benchmark_frame(i,fb.palette(2)),fps=60,seconds=1)
        self.assertEqual(stats.frames+stats.skipped_slots,60)
        self.assertGreater(stats.frames,0)
        self.assertGreater(stats.skipped_slots,0)
        self.assertEqual(stats.packets,2*stats.frames)
    async def test_cli_rejects_before_paint(self):
        s=Session(None,None,None,Settings(grid=16));s.firmware=6;s.mtu=512
        for command in ('benchmark --packet-rate 80','benchmark --packet-rate 80 --experimental-fast --seconds 11','benchmark --palette doom --colors 32'):
            with self.assertRaises(ValueError): await s.run(parser(shell=True).parse_args(command.split()))
        self.assertFalse(s.paint_active)

    async def test_sequential_benchmark_under_overload(self):
        # A periodic test pattern must advance one phase per submitted frame,
        # even when the scheduler skips many requested frame slots.
        r=fb.Framebuffer(FakeSession(),packet_rate=20,delta=False)
        seen=[]
        colors=fb.palette(4)
        def source(index):
            frame=fb.benchmark_frame(index,colors,'checkerboard')
            seen.append((index,frame))
            return frame
        stats=await fb.render_for(r,source,fps=60,seconds=1,sequential=True)
        self.assertGreaterEqual(stats.frames,2)
        self.assertGreater(stats.skipped_slots,0)
        self.assertEqual([i for i,_ in seen],list(range(stats.frames)))
        self.assertTrue(all(a[1]!=b[1] for a,b in zip(seen,seen[1:])))
        self.assertEqual(stats.frames+stats.skipped_slots,60)
        self.assertEqual(stats.packets,4*stats.frames)

    async def test_cli_sequential_only_for_benchmarks(self):
        from unittest.mock import AsyncMock, patch
        s=Session(FakeSession().client,None,None,Settings(grid=16))
        s.firmware=6;s.mtu=512;s.paint_active=True
        for command, expected in [('benchmark --colors 4',True),('demo ball',False)]:
            with patch.object(fb,'render_for',new_callable=AsyncMock) as run:
                await s.run(parser(shell=True).parse_args(command.split()))
                self.assertEqual(run.await_args.kwargs['sequential'],expected)
