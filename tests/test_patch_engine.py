"""Exercise hook insertion using minimal upstream-shaped source fixtures."""
import tempfile
import unittest
from pathlib import Path
from engine.patch_engine import patch

R_MAIN = 'void R_RenderPlayerView (player_t* player)\n{\n    R_SetupFrame (player);\n}\n'
AM_MAP = 'void AM_Drawer (void)\n{\n    if (!automapactive) return;\n}\n'
D_MAIN = 'void D_RunFrame(void) {\n I_FinishUpdate (); // page flip or blit buffer\n I_FinishUpdate (); // page flip or blit buffer\n}\n'

class PatchTests(unittest.TestCase):
    def test_upgrade_and_idempotence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); d=root/'src/doom'; d.mkdir(parents=True)
            # Simulate an installed v0.9.0 hook as well as two untouched files.
            (d/'r_main.c').write_text('#include "curtain_render.inc"\n'+R_MAIN.replace('R_SetupFrame (player);','R_SetupFrame (player);\n    CT_ExportFrame(player); /* CurtainDOOM native frame */'))
            (d/'am_map.c').write_text(AM_MAP); (d/'d_main.c').write_text(D_MAIN)
            patch(root)
            contents={p.name:p.read_bytes() for p in d.iterdir()}
            patch(root)
            self.assertEqual(contents,{p.name:p.read_bytes() for p in d.iterdir()})
            self.assertEqual(contents['r_main.c'].count(b'CT_ExportFrame(player)'),1)
            self.assertEqual(contents['am_map.c'].count(b'CT_ExportMap(plr)'),1)
            self.assertEqual(contents['d_main.c'].count(b'CURTAIN_DOOM_ONLY'),1)
            self.assertIn(b'ct_map_render',contents['curtain_render.inc'])
    def test_reject_mismatch_without_editing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); d=root/'src/doom'; d.mkdir(parents=True)
            (d/'r_main.c').write_text(R_MAIN); (d/'am_map.c').write_text(AM_MAP); (d/'d_main.c').write_text('unexpected')
            with self.assertRaises(ValueError): patch(root)
            self.assertEqual((d/'r_main.c').read_text(),R_MAIN)
            self.assertEqual((d/'am_map.c').read_text(),AM_MAP)
            self.assertFalse((d/'curtain_render.inc').exists())
