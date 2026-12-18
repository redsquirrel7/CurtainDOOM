import unittest
from curtain_cli import painting as p
from curtain_cli.main import parser

class PaintingTests(unittest.TestCase):
    def test_captured_single_pixels(self):
        for x,y,c,head in [(0,0,(255,0,0),'e206006464'),(1,0,(255,0,0),'e206006464'),(0,1,(255,0,0),'e206006464'),(15,0,(0,255,0),'e2063c6464'),(0,15,(0,0,255),'e206786464'),(15,15,(255,255,255),'e206000064'),(4,8,(255,255,0),'e2061e6464'),(0,0,(0,0,0),'e206000000')]:
            m=bytearray(32); m[x*2:x*2+2]=(1<<(15-y)).to_bytes(2,'big')
            self.assertEqual(p.paint([(x,y)],c).payload, bytes.fromhex(head)+m)
    def test_fill_capture(self):
        self.assertEqual(p.paint(p.ALL,(255,0,0)).payload,bytes.fromhex('e206006464')+b'\xff'*32)
        self.assertEqual(p.paint(p.ALL,(0,0,255)).payload,bytes.fromhex('e206786464')+b'\xff'*32)
    def test_lines_capture(self):
        self.assertEqual(p.paint(p.line(0,7,15,7),(255,0,0)).payload,bytes.fromhex('e206006464')+b'\x01\x00'*16)
        self.assertEqual(p.paint(p.line(8,0,8,15),(0,255,0)).payload,bytes.fromhex('e2063c6464')+bytes(16)+b'\xff\xff'+bytes(14))
    def test_entry(self):
        self.assertEqual(p.enter_frame(4),bytes.fromhex('41048001000f')+bytes(15))
    def test_intensity(self):
        self.assertEqual(p.color_bytes((255,0,0),30),bytes.fromhex('00641e'))
        self.assertEqual(p.color_bytes((0,0,0),30),bytes(3))
    def test_validation(self):
        for pts in ([],[(16,0)],[(-1,2)]):
            with self.assertRaises(ValueError): p.paint(pts,(255,0,0))
    def test_parser(self):
        self.assertEqual(parser(shell=True).parse_args(['pixel','0','15','blue']).y,15)
        self.assertEqual(parser(shell=True).parse_args(['line','0','0','15','15','red']).command,'line')
    def test_diagonal(self):
        self.assertEqual(p.line(0,0,15,15),[(i,i) for i in range(16)])
    def test_session_paint_sequence(self):
        import asyncio
        from curtain_cli.main import Session, Settings
        class Client:
            connected=True
            seq=3
            def next_sequence(self):
                self.seq+=1
                return self.seq
            async def send_frames(self, frames, note):
                sent.append(list(frames))
        sent=[]
        def wrap(payload,seq,command_family):
            return [bytes([0x40,seq])+payload]
        s=Session(Client(),None,wrap,Settings(grid=16));s.firmware=6
        async def commands():
            for args in [['paint-start'],['pixel','0','0','red','--brightness','100'],['fill','blue','--brightness','100'],['clear']]:
                await s.run(parser(shell=True).parse_args(args))
        asyncio.run(commands())
        self.assertEqual(len(sent),6)
        self.assertEqual(sent[0],[p.phone_frame(p.reset(),4)])
        self.assertEqual(sent[1],p.enter_frames(5))
        self.assertEqual(sent[2],[p.phone_frame(p.paint([(0,0)],(255,0,0)),6)])
        self.assertEqual(sent[3],[p.phone_frame(p.paint(p.ALL,(0,0,255)),7)])
        self.assertEqual(sent[4],[p.phone_frame(p.reset(),8)])
        self.assertEqual(sent[5],p.enter_frames(9))

    def test_entry_uses_phone_envelope(self):
        import asyncio
        from curtain_cli.main import Session, Settings
        class Client:
            connected=True
            seq=0x0c
            def next_sequence(self):
                self.seq+=1
                return self.seq
            async def send_frames(self, frames, note): sent.extend(frames)
        sent=[]
        def wrap(*args, **kwargs):
            raise AssertionError("Normal wrapper should not be used")
        s=Session(Client(),None,wrap,Settings(grid=16)); s.firmware=6
        asyncio.run(s.enter_paint())
        self.assertEqual(sent, [bytes.fromhex("010d8000000300040ae00e01"),
          bytes.fromhex("410e0000020201f40ae20e")+bytes(497),
          bytes.fromhex("410e8001000f")+bytes(15)])
        self.assertTrue(s.paint_active)
        self.assertEqual(s.mode,'paint')

    def test_disconnect_during_entry(self):
        import asyncio
        from curtain_cli.main import Session, Settings
        class Client:
            connected=True
            seq=0
            def next_sequence(self):
                self.seq+=1
                return self.seq
            async def send_frames(self, frames, note):
                if len(frames)==2: self.connected=False
        s=Session(Client(),None,None,Settings(grid=16)); s.firmware=6
        with self.assertRaises(ConnectionError): asyncio.run(s.enter_paint())
        self.assertFalse(s.paint_active)

    def test_full_pixel_write(self):
        self.assertEqual(p.phone_frame(p.paint([(0,0)],(255,0,0)),5),
          bytes.fromhex("01058000002500260ae2060064648000")+bytes(30))

    def test_entry_invalid_sequence_is_not_sent(self):
        import asyncio
        from curtain_cli.main import Session, Settings
        class Client:
            connected=True
            def next_sequence(self): return 256
            async def send_frames(self, frames, note): self.fail('Invalid entry sent')
        def wrap(payload, seq, command_family):
            raise ValueError("Invalid sequence")
        s=Session(Client(),None,wrap,Settings(grid=16)); s.firmware=6
        with self.assertRaises(ValueError): asyncio.run(s.enter_paint())
        self.assertFalse(s.paint_active)

    def test_geometry_gate(self):
        from curtain_cli.main import Session, Settings
        for g,v,side in [(20,6,'left'),(16,5,'left'),(16,6,'right')]:
            s=Session(None,None,None,Settings(grid=g,controller_side=side));s.firmware=v
            with self.assertRaises(ValueError):s.check_paint()

    def test_captured_reset_and_entry(self):
        self.assertEqual(p.reset().payload, bytes.fromhex("e00e01"))
        self.assertEqual(p.reset().cmd_id, 0x0a)
        self.assertEqual(p.enter_frame(0x0e), bytes.fromhex("410e8001000f")+bytes(15))

    def test_small_mtu_blocks_entry(self):
        import asyncio
        from curtain_cli.main import Session, Settings
        class Client:
            connected=True
            def next_sequence(self):
                raise AssertionError("No write allowed")
        s=Session(Client(),None,None,Settings(grid=16)); s.firmware=6; s.mtu=500
        with self.assertRaisesRegex(ValueError,"ATT MTU"):
            asyncio.run(s.enter_paint())
        self.assertFalse(s.paint_active)
