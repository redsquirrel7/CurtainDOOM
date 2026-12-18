import asyncio
import unittest
from types import SimpleNamespace as NS
from curtain_cli import native_text as n
from curtain_cli.main import Session, Settings, parser

class NativeTests(unittest.TestCase):
    def test_a(self):
        self.assertEqual(n.bitmap('A',(255,0,0)).payload.hex(), 'e20400000c03c01d0061001d0003c000000064')
    def test_abc(self):
        self.assertEqual(n.bitmap('ABC',(255,0,0)).payload.hex(), 'e20400000c03c01d0061001d0003c0000000640c7fc04440444044403b80000000640c3f80404040404040018000000064')
    def test_hello(self):
        expected = 'e2040000' + ''.join('0c'+g+'0064' for g in [
            '7fc00400040004007fc00000','7fc044404440444040400000',
            '7fc000400040004000400000','7fc000400040004000400000',
            '3f804040404040403f800000','000000000000000000000000',
            '7c0003c07c0003c07c000000','3f804040404040403f800000',
            '7fc044004400460039c00000','7fc000400040004000400000',
            '7fc04040404020801f000000'])
        self.assertEqual(n.bitmap('HELLO WORLD',(255,0,0)).payload.hex(), expected)
        self.assertEqual(len(n.bitmap('HELLO WORLD',(0,255,0)).payload),169)
        self.assertEqual(n.bitmap('HELLO WORLD',(0,255,0)).payload[-2:],bytes.fromhex('3be4'))
    def test_playback(self):
        self.assertEqual(n.playback(50,80).payload.hex(),'e205ff0000000000000000001e325002')
        self.assertEqual(n.playback(100,80).payload.hex(),'e205ff0000000000000000001e645002')
    def test_font(self):
        for char in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 !?.-:':
            self.assertEqual(len(n.glyph(char)),12)
    def test_limits(self):
        for message in ('', 'A'*31, 'é','A\nB'):
            with self.assertRaises(ValueError): n.bitmap(message,(255,0,0))
        with self.assertRaises(ValueError): n.bitmap('A',(0,0,0))
    def test_native_session(self):
        session=Session(None,None,None,Settings(grid=16));session.firmware=6
        sent=[]
        async def send(c,label): sent.append(c.payload)
        session.send=send
        asyncio.run(session.run(parser(shell=True).parse_args(['text','ABC','--native','--color','red','--speed','50','--brightness','80'])))
        self.assertEqual(sent,[n.bitmap('ABC',(255,0,0)).payload,n.playback(50,80).payload]);self.assertEqual(session.mode,'native')
    def test_color_words(self):
        for color, expected in [((255,0,0),'0064'),((0,255,0),'3be4'),((0,0,255),'7864'),((255,255,0),'1e64'),((0,255,255),'5a64'),((255,0,255),'9664'),((255,255,255),'0000'),((255,128,0),'0f64')]:
            self.assertEqual(n.color_word(color).hex(), expected)
    def test_modes(self):
        for animation, mode in n.ANIMATIONS.items():
            self.assertEqual(n.playback(50,80,animation).payload[-1],mode)
            self.assertEqual(n.playback(50,80,animation,mode_only=True).payload.hex(), 'e205020000000000000000001e3250'+f'{mode:02x}')
    def test_mode_persists(self):
        session=Session(None,None,None,Settings(grid=16));session.firmware=6
        sent=[]
        async def send(c,label): sent.append(c.payload)
        session.send=send
        async def actions():
            for args in [['text','ABC','--native','--color','green','--animation','right'],['animation','up'],['speed','60'],['brightness','40']]:
                await session.run(parser(shell=True).parse_args(args))
        asyncio.run(actions())
        self.assertEqual(sent[0],n.bitmap('ABC',(0,255,0)).payload)
        self.assertEqual([v[-1] for v in sent[1:]], [3,4,4,4])
        self.assertEqual(sent[2][2],2)
        self.assertEqual(sent[-1][14],40)
    def test_unknown_native_style(self):
        session=Session(None,None,None,Settings(grid=16));session.firmware=6;session.mode='native'
        with self.assertRaises(ValueError): asyncio.run(session.run(parser(shell=True).parse_args(['speed','60'])))
    def test_wrong_firmware(self):
        session=Session(None,None,None,Settings(grid=16));session.firmware=3
        with self.assertRaises(ValueError): asyncio.run(session.run(parser(shell=True).parse_args(['text','ABC','--native'])) )

    def test_background(self):
        for color, word in [((255,0,0),'0064'),((0,255,255),'5a64'),((255,255,255),'0000')]:
            self.assertEqual(n.playback(38,100,'fixed',background=color).payload.hex(),
                             'e205ff00000000000200'+word+'1e266400')
        self.assertEqual(n.playback(38,100,'fixed',background=(0,0,0)).payload.hex(),'e205ff0000000000000000001e266400')
    def test_captured_preset(self):
        self.assertEqual(n.playback(38,100,'left',preset=7).payload.hex(),
                         'e205ff0107006464000000001e266402')
        for preset in range(1,8):
            self.assertEqual(n.playback(38,100,preset=preset).payload[3:8],bytes((1,preset,0,100,100)))
    def test_captured_mixed_glyphs(self):
        words = [(255,255,255)]*3+[(255,0,0)]*8
        expected = 'e20400000c03c01d0061001d0003c0000000000c7fc04440444044403b80000000000c3f804040404040400180000000000c7fc04040404020801f00000000640c7fc04440444044404040000000640c7fc04400440044004000000000640c3f8040404040428033c0000000640c7fc00400040004007fc0000000640c000040407fc040400000000000640c0180004000407f800000000000640c7fc004001b0060c0000000000064'
        self.assertEqual(n.bitmap('ABCDEFGHIJK',(255,0,0),colors=words).payload.hex(),expected)
    def test_custom_gradient(self):
        colors=n.gradient_colors('ABC',(255,0,0),(0,0,255))
        self.assertEqual(colors,[(255,0,0),(255,0,255),(0,0,255)])
        self.assertEqual(n.rainbow_colors('ABC'),[(255,0,0),(0,255,0),(0,0,255)])
    def test_default_native_style_persists(self):
        session=Session(None,None,None,Settings(grid=16));session.firmware=6
        sent=[]
        async def send(c,label): sent.append(c.payload)
        session.send=send
        async def actions():
            for args in [['text','ABC','--background','blue','--preset','7'],['animation','up'],['speed','60'],['brightness','40']]:
                await session.run(parser(shell=True).parse_args(args))
        asyncio.run(actions())
        self.assertEqual(len(sent),5)
        for payload in sent[1:]:
            self.assertEqual(payload[3:12],bytes.fromhex('010700646402007864'))

if __name__=='__main__': unittest.main()
