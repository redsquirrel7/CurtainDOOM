"""Host-side RGB framebuffer for the hardware-tested C2 V6 paint protocol.

No animation uploads, retries, or claims of physical frame acknowledgement.
"""
from __future__ import annotations

import asyncio
import colorsys
import math
import random
import time
from collections import defaultdict
from dataclasses import dataclass, field
from statistics import median

from . import painting

BLACK = (0, 0, 0)
SIZE = 256
MAX_PACKET_RATE = 200
MAX_FPS = 60
SAFE_PACKET_RATE = 40
FAST_MAX_SECONDS = 10


def image_pixels(image, colors=None):
    """Resize a Pillow image, composite alpha over black, optionally quantize."""
    from PIL import Image
    rgba = image.convert('RGBA').resize((16, 16), Image.Resampling.BOX)
    base = Image.new('RGBA', (16, 16), (0, 0, 0, 255))
    base.alpha_composite(rgba)
    rgb = base.convert('RGB')
    if colors is not None:
        if type(colors) is not int or not 2 <= colors <= 32:
            raise ValueError('Palette size must be 2..32')
        rgb = rgb.quantize(colors=colors, dither=Image.Dither.NONE).convert('RGB')
    return tuple(rgb.getdata())


def encode(pixels, brightness=30):
    pixels = tuple(pixels)
    if len(pixels) != SIZE:
        raise ValueError('Expected 256 RGB pixels in row-major order')
    # Normalize zero intensity: hue/saturation are invisible at zero value.
    result = []
    for rgb in pixels:
        c = painting.color_bytes(rgb, brightness)
        result.append(c if c[2] else bytes(3))
    return tuple(result)


def plan(encoded, previous=None):
    """Group changed pixels by actual wire color, not original RGB."""
    if len(encoded) != SIZE or (previous is not None and len(previous) != SIZE):
        raise ValueError('Expected 256 encoded pixels')
    groups = defaultdict(list)
    for i, color in enumerate(encoded):
        if previous is None or previous[i] != color:
            groups[color].append((i % 16, i // 16))
    return [(painting.PaintCommand(b'\xe2\x06' + color + painting.mask(points)), len(points))
            for color, points in groups.items()]


@dataclass
class Stats:
    frames: int = 0
    noop_frames: int = 0
    packets: int = 0
    pixels: int = 0
    skipped_slots: int = 0
    elapsed: float = 0.0

    frame_seconds: list[float] = field(default_factory=list)

    def latency_summary(self):
        if not self.frame_seconds:
            return "No completed frame latency samples"
        times = sorted(t*1000 for t in self.frame_seconds)
        return (f"Frame submission latency (ms; includes pacing): mean {sum(times)/len(times):.2f} | "
                f"median {median(times):.2f} | P95 {times[math.ceil(.95*len(times))-1]:.2f} | "
                f"max {times[-1]:.2f}")

    def summary(self):
        t = max(self.elapsed, 1e-9)
        return (f'{self.frames} frames processed in {self.elapsed:.2f}s | '
                f'{self.frames/t:.2f} host FPS | {self.frames-self.noop_frames} updated frames '
                f'({(self.frames-self.noop_frames)/t:.2f}/s), {self.noop_frames} unchanged | {self.packets} paint writes '
                f'({self.packets/t:.2f}/s) | {self.pixels} pixels selected | '
                f'{self.skipped_slots} target frame slots skipped | '
                f'{self.packets*46/1024:.2f} KiB GATT payload')


class Framebuffer:
    """Exclusive use of an initialized Session while rendering.

    Cache represents successful host submissions only, not a display readback.
    Call invalidate() after any external paint or mode change.
    """
    def __init__(self, session, *, brightness=30, packet_rate=10, delta=True, experimental_fast=False, fixed_palette=None):
        if not math.isfinite(packet_rate) or not 1 <= packet_rate <= MAX_PACKET_RATE:
            raise ValueError(f"Packet rate must be 1..{MAX_PACKET_RATE} writes/s")
        if packet_rate > SAFE_PACKET_RATE and not experimental_fast:
            raise ValueError("Rates above 40 require explicit experimental_fast opt-in")
        painting.color_bytes(BLACK, brightness)
        self.session = session
        self.brightness = brightness
        self.packet_rate = packet_rate
        self.fixed_palette = tuple(fixed_palette) if fixed_palette is not None else None
        if self.fixed_palette is not None:
            validate_palette(self.fixed_palette)
        self.packet_interval = 1 / packet_rate
        self.delta = delta
        self.previous = None
        self.last_write = None
        self.stats = Stats()
        self.lock = asyncio.Lock()

    def invalidate(self):
        self.previous = None

    async def draw_frame(self, pixels):
        async with self.lock:
            started = time.monotonic()
            if self.fixed_palette is not None:
                pixels = quantize_fixed(pixels, self.fixed_palette)
            encoded = encode(pixels, self.brightness)
            if not self.session.client.connected or not self.session.paint_active:
                self.invalidate()
                raise ConnectionError('Painting session is not active; reconnect and initialize')
            updates = plan(encoded, self.previous if self.delta else None)
            try:
                for command, n in updates:
                    if self.last_write is not None:
                        await asyncio.sleep(max(0, self.last_write + self.packet_interval - time.monotonic()))
                    self.last_write = time.monotonic()
                    await self.session.send_paint(command, 'framebuffer pixel mask')
                    if not self.session.client.connected:
                        raise ConnectionError('Disconnected during framebuffer update')
                    self.stats.packets += 1
                    self.stats.pixels += n
            except BaseException:
                self.invalidate()
                raise
            self.previous = encoded
            self.stats.frames += 1
            self.stats.noop_frames += int(not updates)
            self.stats.frame_seconds.append(time.monotonic()-started)
            return len(updates)


def palette(count):
    if type(count) is not int or not 2 <= count <= 32:
        raise ValueError('Palette size must be 2..32')
    return (BLACK,) + tuple(tuple(round(c*255) for c in colorsys.hsv_to_rgb(i/(count-1), 1, 1))
                            for i in range(count-1))


# Fixed palettes for low-resolution first-person game rendering.
DOOM_PALETTES = {
    2: ("101010", "bbbbbb"),
    4: ("101010", "777777", "996644", "cc2222"),
    8: ("101010", "333333", "777777", "bbbbbb", "664422", "aa7744", "cc2222", "eebb44"),
    16: ("101010", "242424", "444444", "777777", "aaaaaa", "eeeeee", "443322", "664422",
         "886644", "bb8855", "661111", "992222", "dd2222", "ff6622", "ffbb44", "447744"),
}
# Use actual black for erased/background pixels.
DOOM_PALETTES = {n: (BLACK,) + tuple(tuple(bytes.fromhex(h)) for h in entries[1:])
                 for n, entries in DOOM_PALETTES.items()}


def validate_palette(colors):
    if not 2 <= len(colors) <= 32 or len(set(colors)) != len(colors):
        raise ValueError("Expected 2..32 distinct palette colors")
    for c in colors:
        painting.color_bytes(c)


def fixed_palette(name, count):
    if name == "rainbow":
        return palette(count)
    if name == "doom":
        if count not in DOOM_PALETTES:
            raise ValueError("DOOM palette supports 2, 4, 8 or 16 colors")
        return DOOM_PALETTES[count]
    if name == "gray":
        if type(count) is not int or not 2 <= count <= 32:
            raise ValueError("Palette size must be 2..32")
        return tuple((round(i*255/(count-1)),)*3 for i in range(count))
    raise ValueError("Unknown fixed palette")


def quantize_fixed(pixels, colors):
    """Deterministic nearest RGB color, no temporal palette changes or dithering."""
    pixels = tuple(tuple(p) for p in pixels)
    if len(pixels) != SIZE:
        raise ValueError("Expected 256 RGB pixels")
    validate_palette(colors)
    mapping = {}
    for p in set(pixels):
        painting.color_bytes(p)
        mapping[p] = min(colors, key=lambda c: sum((a-b)**2 for a,b in zip(p,c)))
    return tuple(mapping[p] for p in pixels)


def benchmark_frame(index, colors, pattern='full'):
    if pattern == 'full':
        return tuple(colors[(i + index) % len(colors)] for i in range(SIZE))
    if pattern == 'checkerboard':
        return tuple(colors[((i%16)//2 + (i//16)//2 + index) % len(colors)] for i in range(SIZE))
    if pattern == 'stripes':
        return tuple(colors[(i%16 + index) % len(colors)] for i in range(SIZE))
    if pattern == 'multicolor':
        # Deterministic busy frame with balanced color groups.
        scramble = lambda i: ((i*73 + index*37) % SIZE)
        return tuple(colors[(scramble(i) ^ (scramble(i) >> 4)) % len(colors)] for i in range(SIZE))
    if pattern == 'sparse':
        out = [BLACK]*SIZE
        out[index % SIZE] = colors[1 + index % (len(colors)-1)]
        return tuple(out)
    raise ValueError('Unknown benchmark pattern')


def demo_frame(name, index, colors):
    if name == 'ball':
        bounce = lambda n: 14 - abs(n % 28 - 14)
        x, y = bounce(index), bounce(index*2+5)
        return tuple(colors[1 + (index//8) % (len(colors)-1)] if (i%16 in (x,x+1) and i//16 in (y,y+1)) else BLACK for i in range(SIZE))
    if name == 'gradient':
        return tuple(colors[1 + ((i%16 + i//16 + index) % (len(colors)-1))] for i in range(SIZE))
    if name == 'matrix':
        greens = ((0,35,0),(0,100,0),(0,180,0),(0,255,0))[-min(4,len(colors)-1):]
        out = []
        for i in range(SIZE):
            x,y=i%16,i//16
            distance = ((index*(1+x%3)//2 + x*7) - y) % 22
            out.append(greens[-1-distance] if distance < len(greens) else BLACK)
        return tuple(out)
    raise ValueError('Unknown demo')


def life_frames(seed=7):
    rng=random.Random(seed)
    live={i for i in range(SIZE) if rng.random()<.28}
    while True:
        yield tuple((0,255,0) if i in live else BLACK for i in range(SIZE))
        nxt=set()
        for i in range(SIZE):
            x,y=i%16,i//16
            n=sum(((y+dy)*16+x+dx) in live for dx in (-1,0,1) for dy in (-1,0,1)
                  if (dx or dy) and 0<=x+dx<16 and 0<=y+dy<16)
            if n==3 or (n==2 and i in live): nxt.add(i)
        live=nxt


async def render_for(renderer, source, *, fps=3, seconds=5, sequential=False):
    """Skip expired time slots; benchmarks can advance once per submitted frame.

    Sequential mode avoids aliasing periodic test patterns against skipped slots.
    Live demos keep wall-clock indexing by default.
    """
    if not math.isfinite(fps) or not 1 <= fps <= MAX_FPS or not math.isfinite(seconds) or not 1 <= seconds <= 30:
        raise ValueError('Use 1..60 FPS and 1..30 seconds')
    if renderer.packet_rate > SAFE_PACKET_RATE and seconds > FAST_MAX_SECONDS:
        raise ValueError('Experimental high-speed runs are limited to 10 seconds')
    start=time.monotonic()
    deadline=start+seconds
    last=-1
    frame_index=0
    try:
        while time.monotonic()<deadline:
            now=time.monotonic()
            slot=max(last+1, int((now-start)*fps))
            due=start+slot/fps
            if due>=deadline:
                await asyncio.sleep(max(0, deadline-time.monotonic()))
                break
            if due>now: await asyncio.sleep(due-now)
            if time.monotonic()>=deadline: break
            renderer.stats.skipped_slots += slot-last-1
            await renderer.draw_frame(source(frame_index if sequential else slot))
            frame_index += 1
            last=slot
        renderer.stats.skipped_slots += max(0, math.ceil(fps*seconds)-last-1)
    finally:
        renderer.stats.elapsed=time.monotonic()-start
    return renderer.stats
