import asyncio
import unittest
from types import SimpleNamespace
from curtain_cli import doom, framebuffer as fb
from curtain_cli.main import parser

class Tests(unittest.IsolatedAsyncioTestCase):
    def test_modes(self):
        raw = bytes([0,0,0,255,255,255])*128
        self.assertEqual(doom.convert_frame(raw), (fb.BLACK,(255,255,255))*128)
        self.assertEqual(doom.convert_frame(raw,'terminal'), (fb.BLACK,(0,255,0))*128)
        edge = doom.convert_frame(raw, 'edge-legacy', threshold=1)
        self.assertEqual(len(edge), 256)
        self.assertTrue(all(p in (fb.BLACK, (255,255,255)) for p in edge))
        self.assertGreater(sum(p != fb.BLACK for p in edge), 0)
        for mode,n in [('gray',4),('color',4),('color8',8)]:
            p=doom.convert_frame(bytes(range(256))*3,mode)
            self.assertEqual(len(p),256)
            self.assertLessEqual(len(set(p)),n)
    def test_invalid(self):
        for value in ('0','-1','0x100000000','blah'):
            with self.assertRaises(ValueError): doom.window_id(value)
        self.assertEqual(doom.window_id('0x1234'),4660)
        with self.assertRaises(ValueError): doom.convert_frame(b'')
    def test_capture_only_selected_window(self):
        c=doom.capture_command(':1',123,True)
        self.assertEqual(c[c.index('-window_id')+1],'123')
        self.assertEqual(c[c.index('-i')+1],':1')
        self.assertIn('crop=iw:trunc(ih*5/6):0:0,scale=16:16:flags=area',c)
        self.assertEqual(c[-1],'pipe:1')
    def test_parser(self):
        p=parser();a=p.parse_args(['doom','--iwad','doom1.wad'])
        self.assertEqual((a.packet_rate,a.fps,a.seconds,a.mode),(20,10,30,'mono'))
        a=p.parse_args(['doom','--window-id','0x123','--mode','curtain','--packet-rate','25'])
        self.assertEqual(a.window_id,291)
        self.assertEqual(a.mode, 'curtain')
        with self.assertRaises(SystemExit): p.parse_args(['doom','--window-id','1','--packet-rate','26'])
    async def test_latest_only(self):
        s=asyncio.StreamReader();latest=doom.LatestFrame()
        s.feed_data(bytes(doom.FRAME_BYTES)+bytes([77])*doom.FRAME_BYTES)
        task=asyncio.create_task(latest.drain(s))
        await latest.ready.wait()
        self.assertEqual(latest.count,2)
        self.assertEqual(latest.raw,bytes([77])*doom.FRAME_BYTES)
        s.feed_eof();await task
        self.assertTrue(latest.ended)
        self.assertIsNone(latest.error)
    async def test_partial_eof(self):
        s=asyncio.StreamReader();latest=doom.LatestFrame()
        s.feed_data(b'a');s.feed_eof();await latest.drain(s)
        self.assertIsNotNone(latest.error)
    async def test_latest_drops_stale(self):
        latest=doom.LatestFrame(); latest.raw=bytes(doom.FRAME_BYTES); latest.count=5; latest.ready.set()
        class Renderer:
            stats=fb.Stats()
            frames=[]
            async def draw_frame(self,p):
                self.frames.append(p)
                if len(self.frames)==1:
                    latest.raw=bytes([255])*doom.FRAME_BYTES; latest.count=9
        r=Renderer()
        discarded=await doom.render_latest(r,latest,mode='mono',threshold=90,fps=15,seconds=.15)
        self.assertEqual(discarded,7)
        self.assertEqual(r.frames,[(fb.BLACK,)*256,((255,255,255),)*256])
    async def test_renderer_integration(self):
        class Session:
            client=SimpleNamespace(connected=True)
            paint_active=True
            commands=[]
            async def send_paint(self,command,label): self.commands.append(command)
        s=Session();r=fb.Framebuffer(s,brightness=25,packet_rate=20)
        await r.draw_frame(doom.convert_frame(bytes([0,0,0,255,255,255])*128))
        self.assertEqual(len(s.commands),2)
        await r.draw_frame(doom.convert_frame(bytes([0,0,0,255,255,255])*128))
        self.assertEqual(len(s.commands),2)

    def test_pre_downsample_preserves_thin_outline(self):
        from PIL import Image, ImageDraw
        im = Image.new('RGB', (64,64), (10,10,10))
        ImageDraw.Draw(im).line((32,8,32,55), fill=(220,220,220), width=2)
        raw = im.tobytes()
        old = im.resize((16,16), Image.Resampling.BOX).tobytes()
        edge = doom.convert_frame(raw, 'edge', 70)
        self.assertEqual(len(edge),256)
        self.assertTrue(all(p in (fb.BLACK,(255,255,255)) for p in edge))
        self.assertGreater(sum(p != fb.BLACK for p in edge),0)
        self.assertLess(sum(p != fb.BLACK for p in edge),80)
        self.assertNotEqual(edge,doom.convert_frame(old,'mono',90))
        green=doom.convert_frame(raw,'edge-green',70)
        self.assertEqual(tuple(p!=fb.BLACK for p in edge),tuple(p!=fb.BLACK for p in green))
        self.assertTrue(all(p in (fb.BLACK,(0,255,0)) for p in green))
        self.assertGreaterEqual(sum(p!=fb.BLACK for p in doom.convert_frame(raw,'edge',50)),sum(p!=fb.BLACK for p in doom.convert_frame(raw,'edge',120)))

    def test_edge_uniform_and_input_validation(self):
        raw=bytes([30])*64*64*3
        for mode in ('edge','edge-green'):
            self.assertEqual(doom.convert_frame(raw,mode,0),(fb.BLACK,)*256)
            with self.assertRaises(ValueError): doom.convert_frame(bytes(768),mode)

    def test_adaptive_contrast_dark_scene(self):
        raw=bytes([10,10,10,50,50,50])*128
        self.assertEqual(doom.convert_frame(raw,'mono',90),(fb.BLACK,)*256)
        self.assertEqual(doom.convert_frame(raw,'contrast',90),(fb.BLACK,(255,255,255))*128)
        self.assertEqual(doom.convert_frame(bytes([50])*768,'contrast',90),(fb.BLACK,)*256)

    def test_custom_curtain_mode(self):
        from PIL import Image, ImageDraw
        im = Image.new('RGB', (64,64), (18,18,18))
        d = ImageDraw.Draw(im)
        d.rectangle((18,18,46,46), outline=(220,220,220), width=2)
        d.rectangle((28,26,36,40), fill=(220,40,30))
        raw = im.tobytes()
        px = doom.convert_frame(raw,'curtain',80)
        self.assertEqual(len(px),256)
        self.assertTrue(all(p in (fb.BLACK,(255,255,255),(255,0,0)) for p in px))
        self.assertGreater(sum(p!=fb.BLACK for p in px),0)
        self.assertGreater(sum(p==(255,0,0) for p in px),0)
        pg = doom.convert_frame(raw,'curtain-green',80)
        self.assertTrue(all(p in (fb.BLACK,(0,255,0)) for p in pg))

    def test_capture_and_preview(self):
        cmd=doom.capture_command(':1',123,True,mode='edge')
        self.assertIn('crop=iw:trunc(ih*5/6):0:0,scale=64:64:flags=area',cmd)
        self.assertEqual(doom.capture_size('edge-legacy'),16)
        self.assertEqual(doom.capture_size('edge-green'),64)
        self.assertEqual(doom.capture_size('curtain'),64)
        args=parser().parse_args(['doom','--window-id','1','--mode','contrast','--preview'])
        self.assertTrue(args.preview)
        rows=doom.terminal_preview((fb.BLACK,(255,255,255))*128).splitlines()
        self.assertEqual(len(rows),16)
        self.assertTrue(all(len(row)==34 and '@@' in row for row in rows))

    async def test_latest_large_frames(self):
        size=64*64*3
        stream=asyncio.StreamReader();latest=doom.LatestFrame(size)
        stream.feed_data(bytes(size)+bytes([123])*size)
        stream.feed_eof();await latest.drain(stream)
        self.assertEqual(latest.count,2)
        self.assertEqual(latest.raw,bytes([123])*size)
        self.assertIsNone(latest.error)
