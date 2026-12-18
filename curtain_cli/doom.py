"""Live capture bridge for a local Chocolate Doom X11/XWayland window.

The game owns input, sound and simulation. Only the latest complete working
RGB image is retained; no game data or desktop recordings are stored.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import sys
import time
from contextlib import suppress
from pathlib import Path

from . import framebuffer as fb

FRAME_BYTES = 16 * 16 * 3
EDGE_SIZE = 64
EDGE_MODES = ('edge', 'edge-green', 'curtain', 'curtain-green')
MODES = ('mono', 'terminal', 'gray', 'color', 'color8', 'edge', 'edge-green', 'edge-legacy', 'contrast', 'curtain', 'curtain-green')

def capture_size(mode):
    return EDGE_SIZE if mode in EDGE_MODES else 16


def window_id(value):
    try:
        n = int(value, 0)
    except (TypeError, ValueError) as exc:
        raise ValueError('Use a decimal or 0x-prefixed X11 window ID') from exc
    if not 1 <= n <= 0xffffffff:
        raise ValueError('A nonzero X11 window ID is required')
    return n


def game_command(iwad, executable='chocolate-doom'):
    return [executable, '-iwad', str(iwad), '-window', '-geometry', '640x480w']


def capture_command(display, wid, crop_hud=False, executable='ffmpeg', *, mode='mono'):
    size = capture_size(mode)
    filters = ('crop=iw:trunc(ih*5/6):0:0,' if crop_hud else '') + f'scale={size}:{size}:flags=area'
    return [executable, '-hide_banner', '-loglevel', 'error', '-nostdin',
            '-f', 'x11grab', '-window_id', str(wid), '-framerate', '30',
            '-draw_mouse', '0', '-i', display, '-an', '-sn', '-dn',
            '-vf', filters, '-pix_fmt', 'rgb24', '-c:v', 'rawvideo',
            '-threads', '1', '-f', 'rawvideo', 'pipe:1']


def _gray_pixels(raw):
    gray = [(299*r + 587*g + 114*b) // 1000 for r, g, b in zip(raw[0::3], raw[1::3], raw[2::3])]
    lo, hi = min(gray), max(gray)
    if hi > lo:
        gray = [((g - lo) * 255) // (hi - lo) for g in gray]
    return gray


def _edge_pixels(raw, threshold, lit=(255, 255, 255)):
    gray = _gray_pixels(raw)
    out = []
    for y in range(16):
        for x in range(16):
            i = y * 16 + x
            left = gray[y * 16 + max(0, x - 1)]
            right = gray[y * 16 + min(15, x + 1)]
            up = gray[max(0, y - 1) * 16 + x]
            down = gray[min(15, y + 1) * 16 + x]
            diag1 = gray[max(0, y - 1) * 16 + max(0, x - 1)]
            diag2 = gray[max(0, y - 1) * 16 + min(15, x + 1)]
            diag3 = gray[min(15, y + 1) * 16 + max(0, x - 1)]
            diag4 = gray[min(15, y + 1) * 16 + min(15, x + 1)]
            gx = (right - left) * 2 + (diag2 - diag1) + (diag4 - diag3)
            gy = (down - up) * 2 + (diag3 - diag1) + (diag4 - diag2)
            mag = min(255, (abs(gx) + abs(gy)) // 3)
            # Slightly favor the center of the screen where the player usually looks.
            dist = max(abs(x - 7.5), abs(y - 7.5)) / 7.5
            mag = min(255, int(mag * (1.12 - 0.32 * dist)))
            out.append(lit if mag >= threshold else fb.BLACK)
    return tuple(out)


def _pre_downsample_edges(raw, threshold, lit):
    """Extract edges at 64x64, then pool strong gradients into 16x16 cells.

    A little Gaussian smoothing suppresses fine wall textures. Use a robust
    gradient reference with a floor so nearly uniform scenes stay dark.
    """
    from PIL import Image, ImageFilter
    n = EDGE_SIZE
    gray = Image.frombytes('RGB', (n, n), raw).convert('L').filter(ImageFilter.GaussianBlur(1.0)).tobytes()
    gradients = []
    for y in range(n):
        for x in range(n):
            gx = abs(gray[y*n+min(n-1,x+2)] - gray[y*n+max(0,x-2)])
            gy = abs(gray[min(n-1,y+2)*n+x] - gray[max(0,y-2)*n+x])
            gradients.append(min(255, gx+gy))
    pooled = []
    for y in range(16):
        for x in range(16):
            cell = sorted((gradients[(y*4+dy)*n+x*4+dx] for dy in range(4) for dx in range(4)), reverse=True)
            # Mean of the strongest four samples retains thin outlines without
            # letting a single noisy sample dominate the entire LED cell.
            pooled.append(sum(cell[:4])/4)
    ref = max(32, sorted(pooled)[int(.95*(len(pooled)-1))])
    return tuple(lit if strength >= 8 and min(255, strength*255/ref) >= threshold else fb.BLACK
                 for strength in pooled)


def _contrast_pixels(raw, threshold):
    gray = [(299*r+587*g+114*b)//1000 for r,g,b in zip(raw[0::3],raw[1::3],raw[2::3])]
    ordered = sorted(gray)
    lo, hi = ordered[25], ordered[230]
    # Avoid amplifying tiny changes in almost-uniform frames.
    span = max(24, hi-lo)
    return tuple((255,255,255) if max(0, min(255, (v-lo)*255/span)) >= max(1,threshold) else fb.BLACK for v in gray)


def _curtain_pixels(raw, threshold, lit=(255,255,255), accent=(255,0,0)):
    """A custom renderer tuned for the 16x16 curtain rather than faithful video.

    Process the scene at 64x64, then preserve only the strongest structural cues:
    wall/door edges, bright object silhouettes, and center-weighted action.
    Some red-dominant cells are accented to make enemies/projectiles easier to spot.
    """
    from PIL import Image, ImageFilter
    n = EDGE_SIZE
    im = Image.frombytes('RGB', (n, n), raw).filter(ImageFilter.GaussianBlur(1.0))
    rgb = list(im.getdata())
    gray = [((299*r + 587*g + 114*b) // 1000) for r, g, b in rgb]
    grads = [0]*(n*n)
    for y in range(n):
        for x in range(n):
            gx = abs(gray[y*n + min(n-1, x+2)] - gray[y*n + max(0, x-2)])
            gy = abs(gray[min(n-1, y+2)*n + x] - gray[max(0, y-2)*n + x])
            grads[y*n + x] = min(255, gx + gy)
    out = []
    for cy in range(16):
        for cx in range(16):
            ys = range(cy*4, cy*4+4)
            xs = range(cx*4, cx*4+4)
            cell_g = []
            cell_edge = []
            red_dom = 0
            for y in ys:
                for x in xs:
                    i = y*n + x
                    g = gray[i]
                    cell_g.append(g)
                    cell_edge.append(grads[i])
                    r, gn, b = rgb[i]
                    red_dom += max(0, r - (gn + b)//2)
            cell_edge.sort(reverse=True)
            edge_score = sum(cell_edge[:5]) / 5
            bright = max(cell_g)
            avg = sum(cell_g) / len(cell_g)
            # Emphasize the center and suppress floor/ceiling clutter.
            center_x = 1.0 - abs(cx - 7.5) / 7.5
            center_y = 1.0 - abs(cy - 8.0) / 8.0
            focus = 0.65 + 0.35 * max(0.0, min(1.0, (center_x + center_y) / 2))
            if cy <= 1 or cy >= 14:
                focus *= 0.45
            elif cy in (2, 13):
                focus *= 0.7
            # Combined structural cue score.
            score = (0.75 * edge_score + 0.30 * bright + 0.18 * avg) * focus
            active = score >= threshold
            if not active:
                out.append(fb.BLACK)
                continue
            # Use red accents sparingly for red-dominant cells near the view center.
            red_mean = red_dom / 16
            if accent != lit and red_mean >= 26 and 3 <= cy <= 12 and 2 <= cx <= 13:
                out.append(accent)
            else:
                out.append(lit)
    return tuple(out)


def convert_frame(raw, mode='mono', threshold=90):
    if mode not in MODES or not 0 <= threshold <= 255:
        raise ValueError('Invalid render mode or threshold')
    size = capture_size(mode)
    if len(raw) != size*size*3:
        raise ValueError(f'Expected {size*size*3} bytes of {size}x{size} RGB24')
    if mode in ('edge', 'edge-green'):
        return _pre_downsample_edges(raw, threshold, (0,255,0) if mode == 'edge-green' else (255,255,255))
    if mode in ('curtain', 'curtain-green'):
        return _curtain_pixels(raw, threshold, (0,255,0) if mode == 'curtain-green' else (255,255,255), (0,255,0) if mode == 'curtain-green' else (255,0,0))
    pixels = tuple(zip(raw[0::3], raw[1::3], raw[2::3]))
    if mode == 'edge-legacy':
        return _edge_pixels(raw, threshold)
    if mode == 'contrast':
        return _contrast_pixels(raw, threshold)
    if mode in ('mono', 'terminal'):
        lit = (255,255,255) if mode == 'mono' else (0,255,0)
        return tuple(lit if (299*r+587*g+114*b) >= threshold*1000 else fb.BLACK
                     for r,g,b in pixels)
    if mode == 'gray':
        pixels = tuple(((299*r+587*g+114*b)//1000,)*3 for r,g,b in pixels)
        return fb.quantize_fixed(pixels, fb.fixed_palette('gray',4))
    return fb.quantize_fixed(pixels, fb.fixed_palette('doom', 4 if mode == 'color' else 8))


def terminal_preview(pixels):
    """A text-only view of the submitted pixels (luminance, not hue)."""
    if len(pixels) != 256:
        raise ValueError('Expected 256 preview pixels')
    levels = ' .:-=+*#%@'
    chars = [levels[round((299*r+587*g+114*b)*9/255000)] for r,g,b in pixels]
    return '\n'.join('|' + ''.join(ch*2 for ch in chars[y*16:(y+1)*16]) + '|' for y in range(16))


class LatestFrame:
    def __init__(self, frame_bytes=FRAME_BYTES):
        self.frame_bytes = frame_bytes
        self.raw = None
        self.count = 0
        self.ready = asyncio.Event()
        self.ended = False
        self.error = None

    async def drain(self, stream):
        try:
            while True:
                raw = await stream.readexactly(self.frame_bytes)
                self.raw = raw
                self.count += 1
                self.ready.set()
        except asyncio.IncompleteReadError as exc:
            if exc.partial:
                self.error = RuntimeError('Capture ended with an incomplete RGB frame')
        except Exception as exc:
            self.error = exc
        finally:
            self.ended = True
            self.ready.set()


async def stop_process(proc):
    if proc is None:
        return
    if proc.returncode is None:
        with suppress(ProcessLookupError):
            proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), 2)
        except TimeoutError:
            with suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()
    # A pipe-producing child may require its stdout buffer drained to finish.


async def find_game_window(proc, display, timeout=20):
    """Only select visible windows of the launched process, never the root."""
    end = time.monotonic() + timeout
    env = dict(os.environ, DISPLAY=display)
    while time.monotonic() < end:
        if proc.returncode is not None:
            raise RuntimeError(f'Chocolate Doom exited ({proc.returncode}); check WAD and game output')
        search = await asyncio.create_subprocess_exec(
            'xdotool', 'search', '--onlyvisible', '--pid', str(proc.pid),
            env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await search.communicate()
        ids = [window_id(s) for s in out.decode().split() if s.isdecimal()]
        if len(ids) == 1:
            return ids[0]
        if len(ids) > 1:
            raise RuntimeError('Multiple game windows found; launch separately and select one with --window-id')
        await asyncio.sleep(.25)
    raise RuntimeError('No visible X11 game window found; use manual X11 launch and --window-id')


async def render_latest(renderer, latest, *, mode, threshold, fps, seconds, game=None, preview=False):
    """Never queue frames or interrupt a partly submitted color-mask frame."""
    await asyncio.wait_for(latest.ready.wait(), 10)
    if latest.raw is None:
        raise RuntimeError('FFmpeg produced no game frames; check X11 window ID and visibility') from latest.error
    start = time.monotonic()
    deadline = start + seconds
    seen = 0
    discarded = 0
    next_preview = start
    try:
        while time.monotonic() < deadline:
            tick = time.monotonic()
            if latest.ended or (game is not None and game.returncode is not None):
                if latest.error:
                    raise RuntimeError('Game capture failed') from latest.error
                break
            if latest.count != seen:
                raw, seq = latest.raw, latest.count
                discarded += max(0, seq-seen-1)
                seen = seq
                pixels = convert_frame(raw, mode, threshold)
                await renderer.draw_frame(pixels)
                if preview and time.monotonic() >= next_preview:
                    print(f"\nCurtainDOOM {mode} | submitted capture {seq}\n{terminal_preview(pixels)}", file=sys.stderr, flush=True)
                    next_preview = time.monotonic()+1
            await asyncio.sleep(max(0, min(deadline, tick+1/fps)-time.monotonic()))
    finally:
        renderer.stats.elapsed = time.monotonic()-start
    return discarded


async def run(session, args):
    session.check_paint()
    display = os.environ.get('DISPLAY')
    if not display:
        raise RuntimeError('DISPLAY is missing; run from your KDE desktop terminal with XWayland enabled')
    if not shutil.which('ffmpeg'):
        raise RuntimeError('Install FFmpeg first')
    game = capture = reader = None
    latest = LatestFrame(capture_size(args.mode)**2*3)
    renderer = None
    try:
        if args.iwad is not None:
            iwad = args.iwad.expanduser().resolve()
            if not iwad.is_file():
                raise ValueError(f'IWAD not found: {iwad}')
            if not shutil.which('chocolate-doom') or not shutil.which('xdotool'):
                raise RuntimeError('Install chocolate-doom and xdotool, or use --window-id')
            env = dict(os.environ, SDL_VIDEODRIVER='x11', DISPLAY=display)
            game = await asyncio.create_subprocess_exec(*game_command(iwad), env=env)
            wid = await find_game_window(game, display)
        else:
            wid = args.window_id
        print(f'CurtainDOOM: capturing X11 window 0x{wid:x}; focus the game for input.', flush=True)
        capture = await asyncio.create_subprocess_exec(*capture_command(display,wid,args.crop_hud,mode=args.mode),
                                                       stdout=asyncio.subprocess.PIPE)
        reader = asyncio.create_task(latest.drain(capture.stdout))
        await asyncio.wait_for(latest.ready.wait(), 10)
        if latest.raw is None or latest.ended:
            raise RuntimeError('No live capture; check game window and FFmpeg output') from latest.error
        await session.enter_paint()
        bright = args.brightness if args.brightness is not None else 25
        renderer = fb.Framebuffer(session, brightness=bright, packet_rate=args.packet_rate)
        print(f'Live {args.mode} rendering for up to {args.seconds}s at {args.packet_rate} writes/s; Ctrl+C stops. '
              'No stored animation uploads. Physical refresh and internal flash behavior are unverified.', flush=True)
        discarded = await render_latest(renderer, latest, mode=args.mode, threshold=args.threshold,
                                         fps=args.fps, seconds=args.seconds, game=game, preview=args.preview)
        if latest.ended and (game is None or game.returncode is None):
            # Capture may end due to a closed/resized/minimized window.
            print('Capture ended early; check whether the game window was closed or resized.', flush=True)
        print(renderer.stats.summary())
        print(renderer.stats.latency_summary())
        print(f'{latest.count} captured frames; {discarded} superseded before submission. Host submissions only.')
    finally:
        # Keep reader draining until FFmpeg is stopped to avoid pipe deadlocks.
        try:
            await stop_process(capture)
        finally:
            if reader is not None:
                reader.cancel()
                with suppress(asyncio.CancelledError):
                    await reader
            await stop_process(game)
        # Leave the last painted frame visible. No implicit write on exit.
        # Attached games are never terminated by this bridge.
