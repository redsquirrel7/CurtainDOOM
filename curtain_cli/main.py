from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
from pathlib import Path
import re
import shlex
import sys
import time
import tomllib
from dataclasses import dataclass

from . import __version__ as VERSION
MAX_FRAMES = 128
C2 = 0x00C2
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "curtain/config.toml"


def mac(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", value):
        raise ValueError("Expected a Bluetooth MAC address (AA:BB:CC:DD:EE:FF)")
    return value.upper()


def bounded(low, high):
    def parse(value):
        try:
            number = int(value)
        except (ValueError, TypeError) as exc:
            raise argparse.ArgumentTypeError("Expected an integer") from exc
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"Expected {low}–{high}")
        return number
    return parse


def positive(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("Expected a finite positive number")
    return number


@dataclass
class Settings:
    device: str | None = None
    owned: tuple[str, ...] = ()
    adapter: str | None = None
    grid: int | None = None
    scan_timeout: float = 5.0
    brightness: int = 30
    speed: int = 75
    controller_side: str = "left"


def settings(args):
    config = {}
    path = Path(args.config).expanduser()
    if path.exists():
        with path.open("rb") as stream:
            config = tomllib.load(stream)
    elif args.config != str(CONFIG):
        raise ValueError(f"Config not found: {path}")
    d = config.get("device", {})
    p = config.get("display", {})
    configured = mac(d["address"]) if d.get("address") else None
    owned = tuple(mac(v) for v in d.get("owned", [])) + tuple(mac(v) for v in args.owned)
    if configured:
        owned += (configured,)
    target = mac(args.device) if args.device else configured
    # The configured grid applies only to its configured device. Other devices need --grid.
    grid = args.grid if args.grid is not None else (d.get("grid") if target == configured and not args.auto else None)
    if grid is not None and grid not in (16, 20):
        raise ValueError("Only 16 or 20 are supported grid settings")
    side = p.get("controller_side", "left")
    if side not in ("left", "right"):
        raise ValueError("controller_side must be left or right")
    return Settings(target, tuple(dict.fromkeys(owned)), args.adapter or d.get("adapter"), grid,
                    positive(args.scan_timeout if args.scan_timeout is not None else d.get("scan_timeout", 5)),
                    bounded(1, 100)(p.get("brightness", 30)), bounded(0, 100)(p.get("speed", 75)), side)


def candidate(device, adv):
    # IOTBT is a family name, not proof that a particular light is a curtain.
    return any((name or "").upper().startswith("IOTBT") for name in (adv.local_name, device.name))


def display_name(device, adv):
    return adv.local_name or device.name or "(unnamed)"


async def discover(s, *, target=None, auto=False, scanner_factory=None):
    if scanner_factory is None:
        from bleak import BleakScanner
        scanner_factory = BleakScanner
    loop = asyncio.get_running_loop()
    first = loop.create_future()
    seen = {}
    approved = set(s.owned)
    if auto and not approved:
        raise ValueError("--auto requires approved device addresses in config or --owned MAC")

    def on_advertisement(device, adv):
        addr = device.address.upper()
        if candidate(device, adv) or addr in approved or addr == target:
            seen[addr] = (device, adv)
        if not first.done() and ((target is not None and addr == target) or (auto and addr in approved)):
            first.set_result((device, adv))

    kwargs = {"bluez": {"adapter": s.adapter}} if s.adapter else {}
    async with scanner_factory(detection_callback=on_advertisement, **kwargs):
        if target is not None or auto:
            try:
                return await asyncio.wait_for(first, s.scan_timeout)
            except TimeoutError as exc:
                raise RuntimeError("No selected/approved curtain advertised before timeout; turn off the phone's Bluetooth and retry") from exc
        await asyncio.sleep(s.scan_timeout)
    return sorted(seen.values(), key=lambda pair: pair[1].rssi, reverse=True)


def list_devices(rows, owned=()):
    if not rows:
        print("No likely Surplife lights found. Make sure the curtain is powered and not connected to your phone.")
        return
    print(f"{'#':>3}  {'NAME':<22} {'ADDRESS':<19} {'RSSI':>7}  STATUS")
    for i, (device, adv) in enumerate(rows, 1):
        status = "approved" if device.address.upper() in owned else "unverified candidate"
        print(f"{i:>3}  {display_name(device, adv):<22} {device.address:<19} {adv.rssi:>4} dBm  {status}")


def rgb(value):
    from PIL import ImageColor
    if ',' in value:
        parts = tuple(int(v.strip()) for v in value.split(','))
        if len(parts) != 3 or any(not 0 <= v <= 255 for v in parts):
            raise ValueError("RGB must be R,G,B with values 0–255")
        return parts
    return ImageColor.getcolor("lime" if value.lower() == "green" else value, "RGB")


def render_text(text, *, grid=16, color=(0,255,0), size=12, scroll=False):
    from PIL import Image, ImageDraw, ImageFont
    if not text.strip() or "\n" in text or "\r" in text:
        raise ValueError("Provide a nonempty single-line message")
    font = ImageFont.load_default(size=size)
    left, top, right, bottom = font.getbbox(text)
    width, height = right-left, bottom-top
    if height > grid:
        raise ValueError("Text too tall; reduce --size")
    if not scroll and width > grid:
        raise ValueError("Text too wide; use --scroll or a smaller --size")
    positions = range(grid, -width-1, -1) if scroll else [(grid-width)//2]
    if len(positions) > MAX_FRAMES:
        raise ValueError(f"Text requires {len(positions)} frames; limit is {MAX_FRAMES}. Shorten the message or reduce --size.")
    frames = []
    for x in positions:
        mask = Image.new("L", (grid, grid))
        ImageDraw.Draw(mask).text((x-left, (grid-height)//2-top), text, font=font, fill=255)
        mask = mask.point(lambda p: 255 if p >= 128 else 0)
        frame = Image.new("RGB", (grid, grid), "black")
        frame.paste(color, (0,0,grid,grid), mask)
        frames.append(frame)
    return frames


def command_parser(sub):
    def add(name, help):
        return sub.add_parser(name, help=help)
    def visual(p, *, speed=False):
        p.add_argument("--brightness", type=bounded(1,100))
        if speed:
            p.add_argument("--speed", type=bounded(0,100))
    for name in ("on", "off", "state"):
        add(name, {"on":"Power on", "off":"Power off", "state":"Read device state"}[name])
    p = add("color", "Set solid color (name, hex or R,G,B)"); p.add_argument("value"); visual(p)
    p = add("play", "Play previously stored animation"); visual(p, speed=True)
    p = add("brightness", "Change brightness of last known color or stored animation"); p.add_argument("value", type=bounded(1,100))
    p = add("speed", "Change stored animation playback speed"); p.add_argument("value", type=bounded(0,100))
    for name in ("image", "gif"):
        p = add(name, "Upload media to animation storage"); p.add_argument("path", type=Path)
        p.add_argument("--resample", choices=("nearest","box","lanczos"), default="box")
        p.add_argument("--mirror", action="store_true"); p.add_argument("--flip", action="store_true")
        p.add_argument("--flash", action="store_true", help="Confirm replacement of stored animation")
        visual(p, speed=True)
    add("paint-start", "Reset and enter experimental painting mode")
    add("clear", "Reset the experimental painting canvas")
    p = add("pixel", "Paint one pixel; coordinates 0..15"); p.add_argument("x", type=bounded(0,15)); p.add_argument("y", type=bounded(0,15)); p.add_argument("value"); visual(p)
    p = add("fill", "Paint all 256 pixels with one color"); p.add_argument("value"); visual(p)
    p = add("line", "Paint a straight line in one mask")
    for coord in ("x0","y0","x1","y1"):
        p.add_argument(coord,type=bounded(0,15))
    p.add_argument("value"); visual(p)
    def frame_options(p, timed=False):
        visual(p)
        p.add_argument("--colors", type=bounded(2,32), default=8)
        p.add_argument("--packet-rate", type=bounded(1,200), default=10, help="Maximum paint writes per second (default 10; >40 requires --experimental-fast)")
        p.add_argument("--experimental-fast", action="store_true", help="Opt in to unverified rates above 40 writes/sec; timed runs max 10 seconds")
        p.add_argument("--palette", choices=("auto","rainbow","doom","gray"), default="auto", help="Fixed RGB palette; auto preserves existing behavior")
        p.add_argument("--full", action="store_true", help="Disable delta rendering")
        if timed:
            p.add_argument("--fps", type=bounded(1,60), default=3)
            p.add_argument("--seconds", type=bounded(1,30), default=5)
    p = add("draw", "Render a temporary still image without uploading animation storage")
    p.add_argument("path", type=Path); frame_options(p)
    p = add("demo", "Run a bounded experimental framebuffer demo")
    p.add_argument("name", choices=("ball","gradient","matrix","life")); frame_options(p, True)
    p = add("benchmark", "Measure host-side painting throughput (not physical FPS)")
    p.add_argument("--pattern", choices=("full","sparse","checkerboard","stripes","multicolor"), default="full"); frame_options(p, True)
    p = add("doom", "Play real DOOM through a live X11 game-window bridge")
    from .doom import window_id, MODES
    def parse_window(value):
        try:
            return window_id(value)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(str(exc)) from exc
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--iwad", type=Path, help="Launch Chocolate Doom using this local IWAD")
    source.add_argument("--window-id", type=parse_window, help="Attach to an already running X11 game window")
    p.add_argument("--mode", choices=MODES, default="mono")
    p.add_argument("--threshold", type=bounded(0,255), default=90, help="Luminance or edge threshold (lower shows more detail)")
    p.add_argument("--fps", type=bounded(1,15), default=10, help="Target host frames/sec")
    p.add_argument("--packet-rate", type=bounded(1,25), default=20, help="Hardware-tested range; default 20")
    p.add_argument("--seconds", type=bounded(1,120), default=30, help="Bounded rendering time; default 30")
    p.add_argument("--preview", action="store_true", help="Print a text preview of submitted frames once per second")
    p.add_argument("--crop-hud", action="store_true", help="Crop bottom sixth of capture when status bar is visible")
    p.add_argument("--brightness", type=bounded(1,100), default=25)
    p = add("doom-native", "Play real DOOM with native 16x16 geometry and game objects")
    p.add_argument("--engine", type=Path, required=True, help="Patched Chocolate Doom executable")
    p.add_argument("--iwad", type=Path, required=True)
    p.add_argument("--style", choices=("outline", "solid"), default="outline")
    p.add_argument("--episode", type=bounded(1,4), default=1)
    p.add_argument("--map", type=bounded(1,32), default=1)
    p.add_argument("--doom2", action="store_true", help="Use Doom II map numbering")
    p.add_argument("--skill", type=bounded(1,5), help="DOOM difficulty; use 1 for curtain-only practice")
    p.add_argument("--curtain-only", action="store_true", help="Blank desktop gameplay; keep window focused, menus visible (new engine required)")
    p.add_argument("--classic", action="store_true", help="Use original first-person renderer without HUD")
    p.add_argument("--intro", action="store_true", help="Play a temporary CURTAINDOOM title before launching")
    p.add_argument("--fps", type=bounded(1,12), default=5)
    p.add_argument("--packet-rate", type=bounded(1,25), default=20)
    p.add_argument("--seconds", type=bounded(1,120), default=60)
    p.add_argument("--brightness", type=bounded(1,100), default=25)
    p.add_argument("--preview", action="store_true")
    p = add("animation", "Change native text animation within the current shell")
    p.add_argument("value", choices=("fixed", "twinkle", "left", "right", "up", "down"))
    p = add("text", "Display native text (default) or upload with --flash"); p.add_argument("message")
    p.add_argument("--animation", "--direction", choices=("fixed", "twinkle", "left", "right", "up", "down"))
    p.add_argument("--color", default="#00FF00"); p.add_argument("--size", type=bounded(8,16), default=12)
    p.add_argument("--scroll", action="store_true")
    p.add_argument("--background", help="Native background color; black disables")
    styles = p.add_mutually_exclusive_group()
    styles.add_argument("--preset", type=bounded(1,7), help="Controller gradient preset (experimental)")
    styles.add_argument("--gradient", nargs=2, metavar=("START", "END"), help="Per-character hue gradient (experimental)")
    styles.add_argument("--rainbow", action="store_true", help="Per-character rainbow (experimental)")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--flash", action="store_true")
    mode.add_argument("--native", action="store_true", help="Explicit native text (default; C2 V6, 16x16)")
    visual(p, speed=True)


def parser(shell=False):
    p = argparse.ArgumentParser(prog="curtain" if not shell else "", description="Local Surplife C2 curtain controller")
    if not shell:
        p.add_argument("--version", action="version", version=VERSION)
        p.add_argument("--config", default=str(CONFIG))
        select = p.add_mutually_exclusive_group()
        select.add_argument("--device", help="Select your own curtain by MAC")
        select.add_argument("--auto", action="store_true", help="Connect to first advertising approved device")
        p.add_argument("--owned", action="append", default=[], metavar="MAC", help="Approve an owned device for this run; repeatable")
        p.add_argument("--adapter", help="Linux Bluetooth adapter (e.g. hci1)")
        p.add_argument("--scan-timeout", type=positive)
        p.add_argument("--grid", type=int, choices=(16,20), help="Confirmed physical grid size; must match installed encoder")
    sub = p.add_subparsers(dest="command", required=True)
    command_parser(sub)
    if not shell:
        sub.add_parser("scan", help="List nearby likely Surplife lights without connecting")
        sub.add_parser("shell", help="Connect once and run interactive commands")
    return p


class UploadFailed(RuntimeError):
    pass


class Session:
    def __init__(self, client, codec, wrap, config):
        self.client, self.codec, self.wrap, self.config = client, codec, wrap, config
        self.brightness = config.brightness
        self.speed = config.speed
        self.last_color = None
        self.mode = None
        self.firmware = None
        self.native_animation = None
        self.native_style = {}
        self.paint_active = False
        self.mtu = None

    async def send(self, command, label):
        if not self.client.connected:
            raise ConnectionError("Disconnected; exit and reconnect")
        frames = self.wrap(command.payload, self.client.next_sequence(), command_family=command.cmd_id)
        await self.client.send_frames(frames, note=label)

    async def query(self):
        self.client.flush_notifications()
        await self.send(self.codec.state_query(), "state")
        deadline = asyncio.get_running_loop().time() + 2.0
        while (remaining := deadline - asyncio.get_running_loop().time()) > 0:
            packet = await self.client.wait_notification(remaining)
            if packet is None:
                break
            state = self.codec.parse_state(packet)
            if state is not None:
                if state.product_id != C2:
                    raise RuntimeError("Not a supported C2 curtain; stopping")
                return state
        raise RuntimeError("No C2 state reply received")

    async def prepare(self):
        profile = await self.client.inspect_gatt()
        uuid = lambda short: f"0000{short}-0000-1000-8000-00805f9b34fb"
        compatible = any(service.uuid.lower() == uuid("ffff") and
                         any(c.uuid.lower() == uuid("ff01") and "write" in c.properties for c in service.characteristics) and
                         any(c.uuid.lower() == uuid("ff02") and "notify" in c.properties for c in service.characteristics)
                         for service in profile.services)
        if not compatible:
            raise RuntimeError("Required lighting GATT service not found; stopping")
        mtu = await self.client.acquire_mtu()
        self.mtu = mtu
        await self.client.subscribe_ff02()
        state = await self.query()
        self.firmware = state.led_version
        self.mode = "play" if state.mode == self.codec.MODE_DIY else ("native" if state.mode == 0x73 else None)
        if state.mode == self.codec.MODE_DIY and state.speed is not None:
            self.speed = state.speed
        elif state.mode == 0x73:
            native_speed = state.to_dict().get("byte9")
            if isinstance(native_speed, int) and 0 <= native_speed <= 100:
                self.speed = native_speed
        print(f"Connected: {self.client.device.address} | product 0x{state.product_id:04X} | firmware V{state.led_version} | MTU {mtu}")

    def check_geometry(self):
        grid = self.config.grid
        if grid is None:
            raise ValueError("Specify the actual physical matrix with --grid 16 or --grid 20 before uploading")
        if (self.codec.GRID, self.codec.PIXELS_PER_FRAME, self.codec.BYTES_PER_FRAME) != (grid, grid*grid, grid*grid*2):
            raise RuntimeError(f"Installed Surplife encoder is {self.codec.GRID}x{self.codec.GRID}; expected {grid}x{grid}. Use the matching patched reference library.")
        return grid

    async def playback(self, speed, brightness):
        await self.send(self.codec.play(1, speed, brightness), "play")
        self.speed, self.brightness, self.mode = speed, brightness, "play"

    def check_paint(self):
        if self.config.grid != 16 or self.firmware != 6 or self.config.controller_side != "left":
            raise ValueError("Experimental painting requires confirmed C2 V6, 16x16, controller_side=left")

    async def send_paint(self, command, label):
        from . import painting
        if not self.client.connected:
            self.paint_active = False
            raise ConnectionError("Disconnected; exit and reconnect")
        frame = painting.phone_frame(command, self.client.next_sequence())
        try:
            await self.client.send_frames([frame], note=label)
        except Exception:
            self.paint_active = False
            raise

    async def enter_paint(self):
        from . import painting
        self.check_paint()
        self.paint_active = False
        if self.mtu is not None and self.mtu < 511:
            raise ValueError("Painting requires ATT MTU >= 511 for the captured 508-byte GATT write")
        if not self.client.connected:
            raise ConnectionError("Disconnected; exit and reconnect")
        await self.send_paint(painting.reset(), "experimental paint reset")
        await asyncio.sleep(0.5)
        if not self.client.connected:
            raise ConnectionError("Disconnected after paint reset")
        # Both GATT writes use the same sequence. Do not send individual
        # ACL fragments: the Bluetooth stack handles those.
        frames = painting.enter_frames(self.client.next_sequence())
        await self.client.send_frames(frames, note="experimental paint entry")
        await asyncio.sleep(0.7)
        if not self.client.connected:
            raise ConnectionError("Disconnected after paint initialization")
        self.paint_active = True
        self.mode = "paint"

    async def run(self, args):
        start = time.monotonic()
        name = args.command
        bright = getattr(args, "brightness", None)
        bright = self.brightness if bright is None else bright
        speed = getattr(args, "speed", None)
        speed = (self.config.speed if name in ("image", "gif", "text") else self.speed) if speed is None else speed
        if name == "doom-native":
            from . import native_doom
            await native_doom.run(self, args)
            return
        if name == "doom":
            from . import doom
            await doom.run(self, args)
            return
        if name in ("draw", "demo", "benchmark"):
            from . import framebuffer as fb
            self.check_paint()
            if args.packet_rate > fb.SAFE_PACKET_RATE and not args.experimental_fast:
                raise ValueError("Rates above 40 writes/sec require --experimental-fast")
            if args.packet_rate > fb.SAFE_PACKET_RATE and getattr(args, "seconds", 0) > fb.FAST_MAX_SECONDS:
                raise ValueError("Experimental high-speed runs are limited to 10 seconds")
            fixed = None if args.palette == "auto" else fb.fixed_palette(args.palette, args.colors)
            if name == "draw":
                from PIL import Image
                with Image.open(args.path.expanduser()) as image:
                    pixels = fb.image_pixels(image, args.colors if fixed is None else None)
            # A fresh renderer sends every pixel on its first frame, including black.
            if not self.paint_active:
                await self.enter_paint()
            renderer = fb.Framebuffer(self, brightness=bright, packet_rate=args.packet_rate, delta=not args.full,
                                      experimental_fast=args.experimental_fast, fixed_palette=fixed)
            print("Experimental RAM-style rendering; physical FPS and internal flash behavior are unverified.", flush=True)
            if name == "draw":
                t = time.monotonic()
                await renderer.draw_frame(pixels)
                renderer.stats.elapsed = time.monotonic()-t
            else:
                colors = fixed or fb.palette(args.colors)
                if name == "benchmark":
                    source = lambda i: fb.benchmark_frame(i, colors, args.pattern)
                elif args.name == "life":
                    life = fb.life_frames()
                    generation, current = -1, None
                    def source(i):
                        nonlocal generation, current
                        while generation < i:
                            current = next(life)
                            generation += 1
                        return current
                else:
                    source = lambda i: fb.demo_frame(args.name, i, colors)
                await fb.render_for(renderer, source, fps=args.fps, seconds=args.seconds,
                                    sequential=(name == "benchmark"))
            print(renderer.stats.summary())
            print(renderer.stats.latency_summary())
            print("Host submissions only; verify visible output for flicker or missing pixels. Use play to restore stored animation.")
            return
        if name in ("paint-start", "clear", "pixel", "fill", "line"):
            from . import painting
            self.check_paint()
            if name in ("paint-start", "clear"):
                await self.enter_paint()
            else:
                color = rgb(args.value)
                points = ([(args.x,args.y)] if name == "pixel" else
                          painting.line(args.x0,args.y0,args.x1,args.y1) if name == "line" else painting.ALL)
                cmd = painting.paint(points, color, bright)
                if not self.paint_active:
                    print("Entering paint mode; the existing visible canvas may be cleared.")
                    await self.enter_paint()
                await self.send_paint(cmd, "paint " + name)
            print(f"{name}: sent ({time.monotonic()-start:.3f}s; display not independently verified)")
            return
        if name in ("on", "off", "color", "play", "text", "image", "gif"):
            self.paint_active = False
        if self.mode == "paint" and name in ("speed", "brightness"):
            raise ValueError("Painting uses per-command --brightness; use play or text to change display mode")
        if name == "state":
            state = await self.query()
            data = state.to_dict()
            if state.mode == 0x73:
                data["mode_name"] = "native_text"
            print(json.dumps(data, indent=2))
            print("Color and brightness are not reliably reported.")
        elif name in ("on", "off"):
            await self.send(self.codec.power(name == "on"), name)
            if self.mode == "paint": self.mode = None
        elif name == "color":
            color = rgb(args.value)
            if color == (0,0,0):
                raise ValueError("Use 'off' for black; solid-color commands ignore RGB value")
            await self.send(self.codec.color_rgb(*color, bright), "color")
            self.last_color, self.brightness, self.mode = color, bright, "color"
        elif name == "animation":
            from . import native_text
            if self.mode != "native" or self.native_animation is None or self.config.grid != 16 or self.firmware != 6:
                raise ValueError("Display native text in this shell before changing animation")
            await self.send(native_text.playback(self.speed, self.brightness, args.value, mode_only=True, **self.native_style), "native text animation")
            self.native_animation = args.value
        elif name == "speed" and self.mode == "native":
            from . import native_text
            if self.config.grid != 16 or self.firmware != 6:
                raise ValueError("Native text controls require confirmed 16x16 C2 V6")
            if self.native_animation is None:
                raise ValueError("Display native text in this shell first; existing formatting is unknown")
            await self.send(native_text.playback(args.value, bright, self.native_animation, **self.native_style), "native text speed")
            self.speed = args.value
        elif name in ("play", "speed"):
            await self.playback(args.value if name == "speed" else speed, bright)
        elif name == "brightness":
            if self.mode == "color" and self.last_color:
                await self.send(self.codec.color_rgb(*self.last_color, args.value), "brightness")
                self.brightness = args.value
            elif self.mode == "play":
                await self.playback(self.speed, args.value)
            elif self.mode == "native":
                from . import native_text
                if self.config.grid != 16 or self.firmware != 6:
                    raise ValueError("Native text controls require confirmed 16x16 C2 V6")
                if self.native_animation is None:
                    raise ValueError("Display native text in this shell first; existing formatting is unknown")
                await self.send(native_text.playback(self.speed, args.value, self.native_animation, **self.native_style), "native text brightness")
                self.brightness = args.value
            else:
                raise ValueError("Current color is unknown; use color NAME --brightness N or play --brightness N")
        elif name == "text" and not args.flash:
            from . import native_text
            if self.config.grid != 16 or self.firmware != 6:
                raise ValueError("Native text requires confirmed 16x16 C2 firmware V6; use --flash for the legacy upload path")
            if args.size != 12:
                raise ValueError("Native text uses a fixed bitmap font; omit --size")
            color = rgb(args.color)
            if args.scroll and args.animation not in (None, "left"):
                raise ValueError("--scroll is an alias for left; omit it with other animation modes")
            colors = (native_text.gradient_colors(args.message, *(rgb(v) for v in args.gradient))
                      if args.gradient else native_text.rainbow_colors(args.message) if args.rainbow else None)
            command = native_text.bitmap(args.message, color, colors=colors)
            animation = args.animation or "left"
            style = {"background": rgb(args.background) if args.background is not None else None,
                     "preset": args.preset}
            control = native_text.playback(speed, bright, animation, **style)
            if max(color) != 255:
                print("Note: native text encodes hue/saturation only; use --brightness to adjust intensity.")
            await self.send(command, "native text bitmap")
            await self.send(control, "native text playback")
            self.mode, self.speed, self.brightness = "native", speed, bright
            self.native_animation = animation
            self.native_style = style
        elif name in ("image", "gif", "text"):
            grid = self.check_geometry()
            if not args.flash:
                raise ValueError("This replaces the stored animation in flash. Repeat with --flash to confirm.")
            if name == "text":
                if args.animation is not None or args.background is not None or args.preset is not None or args.gradient or args.rainbow:
                    raise ValueError("Native animation/background/gradient options cannot be used with --flash")
                images = render_text(args.message, grid=grid, color=rgb(args.color), size=args.size, scroll=args.scroll)
                frames = [self.codec.image_to_frame(list(zip(*[iter(im.tobytes())]*3)), controller_side=self.config.controller_side) for im in images]
            else:
                loaded = self.codec.load_image_frames(args.path, resample=args.resample, max_frames=1 if name == "image" else MAX_FRAMES,
                        controller_side=self.config.controller_side, mirror=args.mirror, flip=args.flip)
                if name == "gif" and loaded.total > len(loaded.frames):
                    raise ValueError(f"Animation exceeds {MAX_FRAMES} frames after timing conversion; shorten it before uploading")
                frames = loaded.frames
            if not self.client.connected:
                raise ConnectionError("Disconnected; exit and reconnect")
            print(f"Uploading {len(frames)} frame(s) ({len(frames)*grid*grid*2} bytes before compression) to flash")
            try:
                await self.client.upload_frames(frames, ack_timeout=4.0, progress=print)
            except Exception as exc:
                raise UploadFailed(f"Upload interrupted: {exc}. Reconnect before trying again.") from exc
            await self.playback(speed, bright)
        print(f"{name}: {'received' if name == 'state' else 'sent'} ({time.monotonic()-start:.2f}s; display not independently verified)")


async def shell(session):
    p = parser(shell=True)
    print("Type help for commands; exit to disconnect. Text is native by default; use --flash for stored media uploads.")
    while session.client.connected:
        try:
            line = await asyncio.to_thread(input, "curtain> ")
        except EOFError:
            return
        try:
            words = shlex.split(line)
            if not words:
                continue
            if words[0] in ("quit", "exit"):
                return
            if words[0] == "help":
                p.print_help(); continue
            try:
                args = p.parse_args(words)
            except SystemExit:
                continue
            await session.run(args)
        except Exception as exc:
            print(f"Error: {exc}", file=sys.stderr)
            # An interrupted/failed flash transfer should not be followed by more commands.
            if not session.client.connected or isinstance(exc, (ConnectionError, UploadFailed)):
                return
    print("Connection lost.")


async def run(args):
    s = settings(args)
    if args.command == "scan":
        list_devices(await discover(s), s.owned)
        return 0
    if args.auto:
        device, adv = await discover(s, auto=True)
        # Apply configured geometry only if this is actually the configured curtain.
        if s.grid is None and s.device and device.address.upper() == s.device:
            with Path(args.config).expanduser().open("rb") as stream:
                s.grid = tomllib.load(stream).get("device", {}).get("grid")
    elif s.device:
        device, adv = await discover(s, target=s.device)
    elif args.command == "shell" and sys.stdin.isatty():
        rows = await discover(s)
        list_devices(rows, s.owned)
        if not rows:
            return 1
        choice = await asyncio.to_thread(input, "Select your own curtain by number (Enter to cancel): ")
        if not choice.strip():
            return 0
        index = int(choice)-1
        if not 0 <= index < len(rows):
            raise ValueError("Invalid selection")
        device, adv = rows[index]
        if device.address.upper() not in s.owned:
            confirmation = await asyncio.to_thread(input, f"Confirm you own or manage {device.address} [y/N]: ")
            if confirmation.lower() not in ("y", "yes"):
                return 0
    else:
        raise ValueError("Select --device MAC, configure an address, or use --auto with approved addresses")
    print(f"Selected {display_name(device, adv)} ({device.address})", flush=True)
    from bleak import BleakClient
    from custom_components.surplife_ble.core import curtain_c2
    from custom_components.surplife_ble.core.client import LightClient
    from custom_components.surplife_ble.core.framing import wrap_magichome_segments
    kwargs = {"bluez": {"adapter": s.adapter}} if s.adapter else {}
    client = LightClient(device, adv, client_factory=lambda d: BleakClient(d, **kwargs))
    session = Session(client, curtain_c2, wrap_magichome_segments, s)
    try:
        await client.connect()
        await session.prepare()
        if args.command == "shell":
            await shell(session)
        else:
            await session.run(args)
    finally:
        await client.disconnect()
    return 0


def main():
    args = parser().parse_args()
    try:
        return asyncio.run(run(args))
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
