"""Run the patched local DOOM engine, consuming its atomic RGB frames."""
from __future__ import annotations

import asyncio
import os
import tempfile
import time
from pathlib import Path

from . import doom, framebuffer as fb

PALETTE = ((0,0,0),(255,255,255),(255,255,0),(255,0,0),(0,255,0))


def decode(raw):
    if len(raw) != 768:
        raise ValueError('Native engine frame must contain exactly 768 bytes')
    pixels = tuple(zip(raw[::3], raw[1::3], raw[2::3]))
    if any(p not in PALETTE for p in pixels):
        raise ValueError('Unexpected native engine palette')
    return pixels


def preview(pixels):
    glyphs = dict(zip(PALETTE, ' #!EG'))
    return '\n'.join('|' + ''.join(glyphs[p]*2 for p in pixels[y*16:(y+1)*16]) + '|' for y in range(16))


# Original 3x5 glyphs, not an asset copied from DOOM.
FONT = {
    'C': ('111','100','100','100','111'), 'U': ('101','101','101','101','111'),
    'R': ('110','101','110','101','101'), 'T': ('111','010','010','010','010'),
    'A': ('010','101','111','101','101'), 'I': ('111','010','010','010','111'),
    'N': ('101','111','111','111','101'), 'D': ('110','101','101','101','110'),
    'O': ('111','101','101','101','111'), 'M': ('101','111','101','101','101'),
}


def intro_frames():
    rows = [''.join(FONT[c][y]+'0' for c in 'CURTAINDOOM') for y in range(5)]
    for offset in range(-15,len(rows[0])):
        yield tuple((0,255,0) if 5<=y<10 and 0<=x+offset<len(rows[0]) and rows[y-5][x+offset]=='1'
                    else fb.BLACK for y in range(16) for x in range(16))


async def intro(renderer):
    for pixels in intro_frames():
        start=time.monotonic()
        await renderer.draw_frame(pixels)
        await asyncio.sleep(max(0,.12-(time.monotonic()-start)))
    renderer.invalidate()
    renderer.stats=fb.Stats()


def read_frame(path):
    # The producer writes to a temporary file and renames after closing it.
    # Opening before stat makes the timestamp and bytes refer to the same inode.
    try:
        with path.open('rb') as stream:
            stamp = os.fstat(stream.fileno())
            raw = stream.read(769)
    except FileNotFoundError:
        return None
    return (stamp.st_ino, stamp.st_mtime_ns), decode(raw)


async def run(session, args):
    session.check_paint()
    engine = args.engine.expanduser().resolve()
    iwad = args.iwad.expanduser().resolve()
    if not engine.is_file() or not os.access(engine, os.X_OK):
        raise ValueError(f'Patched engine not found or executable: {engine}; run engine/build.sh')
    if not iwad.is_file():
        raise ValueError(f'IWAD not found: {iwad}')
    with tempfile.TemporaryDirectory(prefix='curtaindoom-') as tmp:
        frame = Path(tmp) / 'frame.rgb'
        env = dict(os.environ, CURTAIN_DOOM_FRAME=str(frame), CURTAIN_DOOM_STYLE=args.style)
        # Override inherited flags explicitly so a previous launch does not leak settings.
        for flag in ('CURTAIN_DOOM_ONLY','CURTAIN_DOOM_NO_HUD'):
            env.pop(flag,None)
        if getattr(args,'curtain_only',False): env['CURTAIN_DOOM_ONLY']='1'
        if getattr(args,'classic',False): env['CURTAIN_DOOM_NO_HUD']='1'
        cmd = [str(engine), '-iwad', str(iwad), '-window', '-geometry', '640x480w', '-warp', str(args.episode), str(args.map)]
        if args.doom2:
            cmd[-3:] = ['-warp', str(args.map)]
        if getattr(args,'skill',None) is not None: cmd.extend(['-skill',str(args.skill)])
        renderer = None
        if getattr(args,'intro',False):
            await session.enter_paint()
            renderer = fb.Framebuffer(session, brightness=args.brightness, packet_rate=args.packet_rate)
            await intro(renderer)
        game = await asyncio.create_subprocess_exec(*cmd, env=env)
        try:
            print('Starting real DOOM in a window; focus it for controls. Waiting for native 16x16 output.', flush=True)
            deadline = time.monotonic()+30
            while read_frame(frame) is None:
                if game.returncode is not None:
                    raise RuntimeError(f'Patched engine exited ({game.returncode})')
                if time.monotonic() >= deadline:
                    raise RuntimeError('No native frame received; check the engine build and game output')
                await asyncio.sleep(.05)
            if renderer is None:
                await session.enter_paint()
                renderer = fb.Framebuffer(session, brightness=args.brightness, packet_rate=args.packet_rate)
            start = time.monotonic(); deadline = start+args.seconds
            seen = None; next_preview = start; last_update = start
            try:
                while time.monotonic()<deadline and game.returncode is None:
                    tick = time.monotonic()
                    item = read_frame(frame)
                    if item is not None and item[0] != seen:
                        seen,pixels = item
                        await renderer.draw_frame(pixels)
                        last_update = time.monotonic()
                        if args.preview and last_update>=next_preview:
                            print('\nNative frame (# wall/ammo, ! door/low health, E threat/damage, G item/health/player)\n'+preview(pixels), flush=True)
                            next_preview=last_update+1
                    await asyncio.sleep(max(0,min(deadline,tick+1/args.fps)-time.monotonic()))
            finally:
                renderer.stats.elapsed=time.monotonic()-start
                print(renderer.stats.summary(), flush=True)
                print(renderer.stats.latency_summary(), flush=True)
                print('Host submissions only. No stored animation uploads. Physical FPS and internal flash behavior unverified.', flush=True)
        finally:
            await doom.stop_process(game)
