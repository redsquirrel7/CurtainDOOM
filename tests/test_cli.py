import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from curtain_cli.main import Settings, Session, candidate, discover, parser, render_text, rgb, settings


def row(name, addr, rssi=-40):
    return NS(name=name, address=addr), NS(local_name=name, rssi=rssi)

A = '02:00:00:00:00:01'
B = 'AA:BB:CC:DD:EE:01'
C = 'AA:BB:CC:DD:EE:02'


class Scanner:
    calls = []
    def __init__(self, detection_callback, **kwargs):
        self.cb = detection_callback
        self.calls.append(kwargs)
    async def __aenter__(self):
        for r in (row('IOTBTother', C), row('IOTBTdemo', A, -65), row('IOTBTsecond', B, -30), row('Headphones', 'AA:BB:CC:DD:EE:03')):
            self.cb(*r)
        return self
    async def __aexit__(self, *args):
        return None


class Tests(unittest.TestCase):
    def test_scan(self):
        rows = asyncio.run(discover(Settings(scan_timeout=.001), scanner_factory=Scanner))
        self.assertEqual([r[0].address for r in rows], [B,C,A])
    def test_auto_first_approved_not_strongest(self):
        s = Settings(owned=(A,B), adapter='hci1', scan_timeout=.1)
        device, _ = asyncio.run(discover(s, auto=True, scanner_factory=Scanner))
        self.assertEqual(device.address, A)
        self.assertEqual(Scanner.calls[-1], {'bluez': {'adapter':'hci1'}})
    def test_explicit_selection(self):
        device, _ = asyncio.run(discover(Settings(scan_timeout=.1), target=B, scanner_factory=Scanner))
        self.assertEqual(device.address, B)
    def test_auto_requires_approval(self):
        with self.assertRaises(ValueError):
            asyncio.run(discover(Settings(), auto=True, scanner_factory=Scanner))
    def test_candidate_not_any_ble(self):
        self.assertFalse(candidate(*row('Headphones', A)))
        self.assertTrue(candidate(*row('IOTBTdemo', A)))
    def test_text(self):
        f = render_text('HI')
        self.assertEqual(len(f), 1)
        self.assertEqual(f[0].size, (16,16))
        self.assertIsNotNone(f[0].getbbox())
        frames = render_text('HELLO WORLD', scroll=True)
        self.assertTrue(1 < len(frames) <= 128)
        self.assertIsNone(frames[0].getbbox())
        self.assertIsNone(frames[-1].getbbox())
    def test_text_limits(self):
        with self.assertRaises(ValueError): render_text('HELLO WORLD')
        with self.assertRaises(ValueError): render_text('W'*200, scroll=True)
    def test_color(self):
        self.assertEqual(rgb('red'), (255,0,0))
        self.assertEqual(rgb('#00ff00'), (0,255,0))
        self.assertEqual(rgb('1,2,3'), (1,2,3))
        with self.assertRaises(ValueError): rgb('256,0,0')
    def test_parser(self):
        a = parser().parse_args(['--auto','--owned',A,'text','HELLO WORLD','--scroll','--flash','--speed','75'])
        self.assertTrue(a.flash and a.scroll and a.auto)
        self.assertEqual(a.message,'HELLO WORLD')
    def test_config_geometry_not_transferred(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'config.toml'
            p.write_text(f'[device]\naddress="{A}"\ngrid=16\n')
            s = settings(parser().parse_args(['--config',str(p),'--device',B,'state']))
            self.assertIsNone(s.grid)
            self.assertEqual(s.owned,(A,))
    def test_geometry_guard(self):
        session = Session(None, NS(GRID=20, PIXELS_PER_FRAME=400, BYTES_PER_FRAME=800), None, Settings(grid=16))
        with self.assertRaises(RuntimeError): session.check_geometry()
    def test_no_flash_without_flag(self):
        codec = NS(GRID=16, PIXELS_PER_FRAME=256, BYTES_PER_FRAME=512, image_to_frame=lambda pixels, **kwargs: pixels)
        session = Session(None, codec, None, Settings(grid=16))
        with self.assertRaisesRegex(ValueError, 'flash'):
            asyncio.run(session.run(parser(shell=True).parse_args(['image','test.png'])))

if __name__ == '__main__':
    unittest.main()
