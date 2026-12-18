#!/usr/bin/env python3
"""Apply the CurtainDOOM hook to a dedicated Chocolate Doom 3.1.1 checkout."""
import re
import sys
from pathlib import Path


def patch(root):
    map_target = Path(root) / 'src/doom/am_map.c'
    map_text = map_target.read_text()
    map_hook = '    CT_ExportMap(plr); /* CurtainDOOM native automap */'
    map_decl = 'extern void CT_ExportMap(player_t *player);'
    if map_hook in map_text or map_decl in map_text:
        if map_hook not in map_text or map_decl not in map_text:
            raise ValueError('Partial existing automap patch; use a clean checkout')
    else:
        map_pattern = r'void AM_Drawer\s*\(void\)\s*\{\s*if \(!automapactive\) return;'
        matches = list(re.finditer(map_pattern, map_text))
        if len(matches) != 1:
            raise ValueError('Upstream automap hook differs; expected Chocolate Doom 3.1.1')
        m = matches[0]
        map_text = map_text[:m.start()] + map_decl + '\n\n' + m.group() + '\n' + map_hook + map_text[m.end():]
    main_target = Path(root) / 'src/doom/d_main.c'
    main_text = main_target.read_text()
    blank_marker = '/* CurtainDOOM optional control-only desktop */'
    if blank_marker not in main_text:
        pattern = r'I_FinishUpdate \(\);[ \t]*// page flip or blit buffer'
        # The normal update is the second occurrence (the first is the wipe path).
        matches = list(re.finditer(pattern, main_text))
        if len(matches) != 2:
            raise ValueError('Upstream desktop update differs; expected Chocolate Doom 3.1.1')
        m = matches[1]
        replacement = """/* CurtainDOOM optional control-only desktop */
            if (getenv("CURTAIN_DOOM_ONLY") && getenv("CURTAIN_DOOM_FRAME") &&
                gamestate == GS_LEVEL && !menuactive && !paused && I_VideoBuffer)
            {
                static pixel_t saved[SCREENWIDTH * SCREENHEIGHT];
                int i, dark = I_GetPaletteIndex(0, 0, 0);
                memcpy(saved, I_VideoBuffer, sizeof(saved));
                for (i = 0; i < SCREENWIDTH * SCREENHEIGHT; ++i)
                    I_VideoBuffer[i] = dark;
                I_FinishUpdate ();
                memcpy(I_VideoBuffer, saved, sizeof(saved));
            }
            else I_FinishUpdate ();"""
        main_text = main_text[:m.start()] + replacement + main_text[m.end():]
    target = Path(root) / 'src/doom/r_main.c' 
    text = target.read_text()
    hook = '    CT_ExportFrame(player); /* CurtainDOOM native frame */'
    include = '#include "curtain_render.inc"'
    needle = r'void R_RenderPlayerView\s*\(player_t\* player\)\s*\{\s*R_SetupFrame \(player\);'
    if include in text or hook in text:
        if include not in text or hook not in text:
            raise ValueError('Partial existing patch; use a clean checkout')
    else:
        matches = list(re.finditer(needle, text))
        if len(matches) != 1:
            raise ValueError('Upstream hook differs; expected Chocolate Doom 3.1.1')
        m = matches[0]
        text = text[:m.start()] + include + '\n\n' + m.group() + '\n' + hook + text[m.end():]
        target.write_text(text)
    map_target.write_text(map_text)
    main_target.write_text(main_text)
    (target.parent / 'curtain_render.inc').write_bytes(Path(__file__).with_name('curtain_render.inc').read_bytes())


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Usage: patch_engine.py SOURCE_DIRECTORY')
    patch(sys.argv[1])
