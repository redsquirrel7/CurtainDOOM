import asyncio
import unittest
from types import SimpleNamespace
from PIL import Image
from curtain_cli import framebuffer as fb
from curtain_cli.main import Session, Settings, parser
from curtain_cli import painting


class FakeSession:
    def __init__(self):
        self.client=SimpleNamespace(connected=True)
        self.paint_active=True
        self.commands=[]
        self.fail=False
    async def send_paint(self, command, label):
        if self.fail: raise OSError('write failed')
        self.commands.append(command)


class Tests(unittest.IsolatedAsyncioTestCase):
    def test_plan_full_and_delta(self):
        old=fb.encode([fb.BLACK]*256,100)
        pixels=[fb.BLACK]*256; pixels[0]=pixels[255]=(255,0,0)
        new=fb.encode(pixels,100)
        self.assertEqual(fb.plan(new,old),[(painting.paint([(0,0),(15,15)],(255,0,0)),2)])
        self.assertEqual(fb.plan(old,new),[(painting.paint([(0,0),(15,15)],fb.BLACK),2)])
        self.assertEqual(fb.plan(new,new),[])
        self.assertEqual(sum(n for _,n in fb.plan(new)),256)
    def test_wire_color_grouping(self):
        a=fb.encode([(1,0,0),(0,1,0)]+[fb.BLACK]*254,1)
        self.assertEqual(len(fb.plan(a)),1)
    def test_invalid_frames(self):
        with self.assertRaises(ValueError): fb.encode([fb.BLACK]*255)
        with self.assertRaises(ValueError): fb.encode([(256,0,0)]*256)
    def test_image(self):
        image=Image.new('RGBA',(32,32),(255,0,0,0))
        self.assertEqual(fb.image_pixels(image,2),(fb.BLACK,)*256)
        image=Image.new('RGB',(16,16));image.putdata([(i,i,255-i) for i in range(256)])
        self.assertLessEqual(len(set(fb.image_pixels(image,8))),8)
    def test_palette_and_workloads(self):
        for n in (2,4,8,16,32):
            colors=fb.palette(n)
            self.assertEqual(len(set(fb.encode([colors[i%n] for i in range(256)],30))),n)
            first=fb.encode(fb.benchmark_frame(0,colors),30)
            second=fb.encode(fb.benchmark_frame(1,colors),30)
            self.assertEqual(len(fb.plan(second,first)),n)
            self.assertEqual(sum(c for _,c in fb.plan(second,first)),256)
        colors=fb.palette(8)
        a=fb.encode(fb.benchmark_frame(0,colors,'sparse'),30)
        b=fb.encode(fb.benchmark_frame(1,colors,'sparse'),30)
        self.assertEqual(sum(n for _,n in fb.plan(b,a)),2)
    def test_demos(self):
        for n in (2,4,8,32):
            for name in ('ball','gradient','matrix'):
                pixels=fb.demo_frame(name,12,fb.palette(n))
                self.assertEqual(len(pixels),256)
                self.assertLessEqual(len(set(pixels)),n)
        life=fb.life_frames()
        self.assertEqual(next(life),next(fb.life_frames()))
        self.assertEqual(len(next(life)),256)
    async def test_draw_delta_and_erase(self):
        s=FakeSession(); r=fb.Framebuffer(s,packet_rate=40,brightness=100)
        p=[fb.BLACK]*256
        self.assertEqual(await r.draw_frame(p),1)
        p[16]=(255,0,0)
        self.assertEqual(await r.draw_frame(p),1)
        self.assertEqual(s.commands[-1],painting.paint([(0,1)],(255,0,0)))
        self.assertEqual(await r.draw_frame(p),0)
        p[16]=fb.BLACK
        self.assertEqual(await r.draw_frame(p),1)
        self.assertEqual(s.commands[-1],painting.paint([(0,1)],fb.BLACK))
        self.assertEqual((r.stats.frames,r.stats.packets,r.stats.pixels),(4,3,258))
        self.assertEqual(r.stats.noop_frames,1)
    async def test_full_and_invalidation(self):
        s=FakeSession();r=fb.Framebuffer(s,packet_rate=40,delta=False)
        await r.draw_frame([fb.BLACK]*256)
        await r.draw_frame([fb.BLACK]*256)
        self.assertEqual(r.stats.packets,2)
        r.delta=True;r.invalidate()
        self.assertEqual(await r.draw_frame([fb.BLACK]*256),1)
    async def test_failure_invalidates(self):
        s=FakeSession();r=fb.Framebuffer(s,packet_rate=40)
        await r.draw_frame([fb.BLACK]*256)
        s.fail=True
        with self.assertRaises(OSError): await r.draw_frame([(255,0,0)]*256)
        self.assertIsNone(r.previous)
        s.fail=False;s.client.connected=False
        with self.assertRaises(ConnectionError): await r.draw_frame([fb.BLACK]*256)
    async def test_cancellation_invalidates(self):
        s=FakeSession();r=fb.Framebuffer(s,packet_rate=40)
        await r.draw_frame([fb.BLACK]*256)
        async def cancel(*args): raise asyncio.CancelledError()
        s.send_paint=cancel
        with self.assertRaises(asyncio.CancelledError): await r.draw_frame([(255,0,0)]*256)
        self.assertIsNone(r.previous)
    async def test_pacing(self):
        import time
        s=FakeSession();r=fb.Framebuffer(s,packet_rate=20)
        start=time.monotonic()
        await r.draw_frame(fb.benchmark_frame(0,fb.palette(4)))
        self.assertGreaterEqual(time.monotonic()-start,.14)
    async def test_bounded_stream(self):
        s=FakeSession();r=fb.Framebuffer(s,packet_rate=40)
        stats=await fb.render_for(r,lambda i:fb.benchmark_frame(i,fb.palette(2)),fps=4,seconds=1)
        self.assertGreaterEqual(stats.frames,1)
        self.assertLessEqual(stats.frames,4)
        self.assertEqual(stats.packets,stats.frames*2)
        self.assertGreaterEqual(stats.elapsed,.99)
        self.assertEqual(stats.frames+stats.skipped_slots,4)
    def test_parser(self):
        p=parser(shell=True)
        a=p.parse_args(['benchmark','--colors','16','--fps','10','--packet-rate','40','--full'])
        self.assertTrue(a.full);self.assertEqual(a.colors,16)
        self.assertEqual(p.parse_args(['demo','matrix']).seconds,5)
        self.assertEqual(p.parse_args(['draw','file.png']).colors,8)
    async def test_cli_uses_paint_only(self):
        class Client:
            connected=True
            seq=0
            def next_sequence(self): self.seq=(self.seq+1)%256;return self.seq
            async def send_frames(self,frames,note): sent.extend(frames)
        sent=[];s=Session(Client(),None,None,Settings(grid=16));s.firmware=6;s.mtu=512
        # No standard wrapper or codec is available; only paint path may run.
        args=parser(shell=True).parse_args(['benchmark','--colors','2','--fps','1','--seconds','1','--packet-rate','40'])
        await s.run(args)
        self.assertEqual([len(x) for x in sent],[12,508,21,46,46])
        self.assertTrue(s.paint_active)
