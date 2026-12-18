import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from curtain_cli import native_doom as nd
from curtain_cli.main import parser, VERSION

class NativeDoomTests(unittest.IsolatedAsyncioTestCase):
    def test_decode_and_preview(self):
        pixels = nd.decode(bytes([255,0,0,0,255,0])*128)
        self.assertEqual(len(pixels),256)
        self.assertEqual(pixels[:2],((255,0,0),(0,255,0)))
        self.assertIn('EEGG',nd.preview(pixels))
        for raw in (b'',bytes([17])*768,bytes(769)):
            with self.assertRaises(ValueError): nd.decode(raw)
    def test_atomic_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'frame'; self.assertIsNone(nd.read_frame(p))
            q=p.with_suffix('.tmp');q.write_bytes(bytes(768));q.replace(p)
            a=nd.read_frame(p);self.assertEqual(a[1],((0,0,0),)*256)
            q.write_bytes(bytes([255,0,0])*256);q.replace(p)
            b=nd.read_frame(p);self.assertNotEqual(a[0],b[0]);self.assertEqual(b[1][0],(255,0,0))
    def test_parser_and_version(self):
        args=parser().parse_args(['doom-native','--engine','game','--iwad','doom1.wad'])
        self.assertEqual((args.fps,args.packet_rate,args.style,args.seconds),(5,20,'outline',60))
        self.assertEqual(VERSION,'1.0.0rc1')
        a=parser().parse_args(['doom-native','--engine','game','--iwad','doom1.wad','--skill','1','--curtain-only','--classic','--intro'])
        self.assertTrue(a.curtain_only and a.classic and a.intro)
        self.assertEqual(a.skill,1)
    def test_intro(self):
        frames=list(nd.intro_frames())
        self.assertGreater(len(frames),40)
        self.assertTrue(all(len(f)==256 and set(f)<=set(nd.PALETTE) for f in frames))
        self.assertGreater(len(set(frames)),30)
        self.assertTrue(any((0,255,0) in f for f in frames))
    async def test_fake_engine_and_renderer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);engine=root/'game';iwad=root/'doom1.wad';iwad.touch()
            engine.write_text('#!/usr/bin/env python3\nimport os,time\nfrom pathlib import Path\np=Path(os.environ["CURTAIN_DOOM_FRAME"])\nfor i in range(30):\n q=p.with_suffix(".tmp"); q.write_bytes(bytes([255,0,0])*256 if i%2 else bytes(768)); q.replace(p);time.sleep(.07)\n')
            engine.chmod(0o700)
            class Session:
                client=SimpleNamespace(connected=True); paint_active=True
                commands=[]
                def check_paint(self): pass
                async def enter_paint(self): pass
                async def send_paint(self,command,label): self.commands.append(command)
            args=SimpleNamespace(engine=engine,iwad=iwad,style='outline',episode=1,map=1,doom2=False,brightness=25,packet_rate=20,fps=5,seconds=.8,preview=False)
            session=Session(); await nd.run(session,args); self.assertGreater(len(session.commands),0)
