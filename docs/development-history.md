# Historical development notes (v0.1–v0.9)

These notes describe older releases and may contain superseded instructions. For current installation and safety limits, see the main README.

# Curtain CLI v0.8.0

New in v0.8.0: custom CurtainDOOM rendering modes optimized for the 16x16 LED curtain.

# Curtain CLI v0.7.2

New in v0.7.2: pre-downsample edge detection, green outlines, adaptive contrast, and optional terminal previews.

# Curtain CLI v0.6.2

A Linux-first command line controller for compatible Surplife IOTBT C2 LED curtains. It reuses the installed Surplife library rather than vendoring its implementation. It was developed against the interfaces in upstream commit `88b659b8bcff8f5223bf5bfc354f2c87056adeba` (https://github.com/oliv3r/ha-surplife-ble), with your already working `GRID = 16` modification. Keep that patched dependency installed in the same Python virtual environment. The new wrapper has not been tested on physical hardware by its author.

## Install

Extract this directory into `~/projects/led-curtain`. From that directory:

```sh
source reference/ha-surplife-ble/.venv/bin/activate
python -m pip install --no-deps -e ./curtain-cli
mkdir -p ~/.config/curtain
# Only copy if you do not already have a config file.
cp -n curtain-cli/config.example.toml ~/.config/curtain/config.toml
curtain --help
```

If the reference library is installed in a different virtual environment, activate that one instead. The old example used a 16×16 curtain; the current example requires you to set your own address. Change the MAC, adapter and physical grid for other hardware. For a new device, first use `curtain scan`, and specify `--device MAC` and `--grid 16` (or 20 if the actual physical grid and installed encoder both match). The project does not modify the dependency or guess the matrix size. `--config PATH` selects a different config. Global flags precede the subcommand.

## Discover and select

```sh
curtain scan
curtain --scan-timeout 10 scan
curtain --device 02:00:00:00:00:01 state
curtain --auto shell
```

Scanning lists IOTBT-family advertisements and approved addresses, sorted by RSSI. They are candidates, not proof of a curtain; other lights may share the prefix. Discovery cannot see every non-advertising or incompatible device. No devices are connected during `scan`. Selecting a device by MAC indicates that you own or are authorized to control it. With no configured address, `shell` offers a numbered selection. `--auto` connects to the first advertising approved address; add your own curtain addresses to `device.owned` or repeat `--owned MAC`. It never auto-selects an unapproved neighboring device. The selected device's lighting GATT service and C2 state are checked before any display-changing command. It does not try other devices if the selected one fails validation.

## Use

```sh
curtain shell
```

Inside the persistent shell:

```text
state
color red
color '#00ff00' --brightness 40
brightness 25
image test-pattern.png --resample nearest --flash
gif animation.gif --speed 75 --flash
text HI --flash
text "HELLO WORLD" --scroll --speed 75 --color red --flash
speed 85
play --speed 75 --brightness 30
on
off
exit
```

The same commands work as standalone calls, e.g. `curtain color red`. Use quoted hex colors. Image loads one frame; GIF loads multiple frames. `--flash` explicitly permits replacing the currently stored animation. Each upload checks protocol acknowledgments and aborts on failure. No automatic retry. `play` and `speed` reuse the stored animation rather than uploading it again. `brightness` can reuse the last known color in a session or replay a stored animation; unknown color cannot be inferred from the state. Playback brightness defaults to configured brightness (not a device readback), so set it explicitly if needed. For solid black use `off` because the solid color command ignores RGB value. All commands remain local.

## Design choices and limits

- Discovery for a selected or approved device returns on the first matching advertisement, unlike a fixed-duration full scan. Shell connects and subscribes only once. BLE time is still hardware-dependent. No promise of exact latency.
- Matrix must match installed encoder. The existing 20×20 reference needs the already-tested 16×16 modification for your curtain. Other model and firmware combinations are unverified. The configured geometry is not automatically applied to a different selected address.
- PNG/JPEG/GIF and explicit `text --flash` use the verified flash upload path; native text is now the default. Volatile framebuffer, live streaming and DOOM are not implemented. Avoid repeated flash uploads as a live display mechanism.
- Conservative limit of 128 frames for GIF and text. Oversize animations fail rather than silently truncating; GIF durations can be converted to frame repetitions by the reference library. Actual scroll speed depends on firmware. Media defaults to speed 75 and brightness 30 in the provided configuration.
- State only reliably reports power; brightness and color cannot be read back accurately. CLI timings describe host-side command completion, not physical display latency.
- No raw-write, firmware-update, cloud, GUI or background service functionality.

## Offline tests

```sh
cd ~/projects/led-curtain/curtain-cli
python -m unittest discover -s tests -v
```

Tests cover discovery with mock advertisements, first-approved selection, text generation, argument parsing, geometry and flash safeguards. They do not prove hardware compatibility or upload latency. Use the known-good test pattern for your initial real device upload.

## v0.2.0 — experimental native scrolling text

Keep the working 16x16 Surplife reference library and existing configuration.
Use `curtain text "ABC" --native --color red --speed 50 --brightness 80`
for a first test on your C2 V6 curtain. Native mode always scrolls; do not use
`--flash` or a custom `--size` with it. The old flash-based text path is unchanged.
`--native` supports uppercase ASCII letters, digits, spaces and !?.-: (lowercase
is converted to uppercase); red and green are the only supported native color
presets. Green uses the captured 3be4 color value; the precise hue mapping is
not yet verified. Messages are capped at 30 characters (11 is the longest
message observed in the source capture). Other glyphs use a generated 5x7 font.
Native text uses the two captured E2 commands, not the EA animation flash
upload sequence. Actual persistence and firmware flash wear are unknown.
`speed` and `brightness` use native playback controls when native mode is
active, with the current session or configured defaults for the other value.
`play` returns to the stored animation. Playback controls use the captured
left-scrolling, default foreground/background settings, so they may replace
custom settings from the phone. No hardware tests have been run on this release.

## v0.3.0 — native colors and animations (experimental)

The `green` name now means full-intensity green (`#00FF00`) in CLI color parsing.
Native text retains the hardware-tested red and green values. Other RGB inputs
are converted to a hypothesized 9-bit hue and 7-bit saturation word. RGB value
is not separately encoded: adjust `--brightness` globally. Native black is
rejected. Exact color accuracy is not yet hardware-verified.

```sh
curtain text "HELLO WORLD" --native --color blue --animation right
curtain text "HI" --native --color white --animation fixed
curtain shell
```
Inside the shell, display native text, then use `animation up`, `speed 60` or
`brightness 40`. Animation options: fixed, twinkle, left, right, up, down.
`--direction` is an alias for `--animation`. These controls preserve the last
animation within that session. If the session starts with native text already
playing, resend text first; its previous style and brightness cannot be read
reliably. No gradient or background controls yet: the capture shows changes,
but precise option values and flag meanings remain unresolved.

All new modes and color conversion are offline-tested, not hardware-tested.
`--native` is still explicit, and flash uploads still require `--flash`.
Native text internal persistence remains unknown.

## v0.4.0 — native text by default, background and gradients

Based on v0.3.0 and the supplied gradient/background capture.

```sh
curtain text "HELLO WORLD" --color red
curtain text "HI" --color white --background blue --animation fixed
curtain text "HELLO WORLD" --preset 7
curtain text "HELLO WORLD" --gradient red blue
curtain text "HELLO WORLD" --rainbow
curtain text "HELLO WORLD" --scroll --flash
```

`--native` remains accepted. `--flash` opts into the previous media upload path,
with its existing confirmation and geometry checks; native-only formatting
flags cannot be combined with `--flash`. Native text remains scoped to the
confirmed C2 V6 16x16 model. `--scroll` defaults to left scrolling in native mode.
The native 30-character cap is unchanged.

`--background black` disables the background. White is an enabled background
with a zero hue/saturation word, not disabled. Colors are hue/saturation only;
intensity is global. `--preset 1` through `--preset 7` reproduce the controller's
observed preset fields, including the captured constant 0x6464 whose role is
not established. The appearance of individual presets is not yet labeled.
`--gradient START END` assigns each glyph an interpolated hue and saturation
(shortest hue arc); `--rainbow` cycles hue across glyphs. These are custom
host-generated per-character effects, not necessarily the same as controller
presets. Both are experimental. Presets and custom gradients are mutually
exclusive. Five additional exact font glyphs (F, G, I, J, K) were recovered.

Within a shell, `animation`, `speed`, and `brightness` retain the known
background and preset. A new `text` command resets formatting unless specified.
After reconnecting, resend text to establish the current style before changing
playback controls. The use of a full style packet with background enabled,
combining background and preset, and rendering of custom per-glyph colors
remain hardware-test items. The capture confirms the preset-7 full packet and
the mixed-color glyph payload byte-for-byte; background-only updates use a
different selector (0x01), so the full-style background packet is inferred.
Native commands do not use the EA animation flash-upload path, but persistence
and actual internal flash behavior remain unverified.

## v0.5.0 — experimental temporary painting

Only the confirmed 16x16 C2 V6 with controller on the left is supported. Use
`curtain shell` for cumulative painting; each new session enters the painting
mode on the first painting command, which may clear the previous visible canvas.

```text
paint-start
pixel 0 0 red --brightness 100
pixel 15 0 green --brightness 100
pixel 0 15 blue --brightness 100
pixel 15 15 white --brightness 100
line 0 7 15 7 yellow --brightness 100
pixel 0 0 black
fill blue --brightness 30
clear
play
```

`paint-start` and `clear` now use the captured reset and entry sequence (see v0.5.2 below). `fill` and `line` send one
37-byte application payload each after entry. Brightness is per command,
defaulting to the current session setting. HSV intensity scaling is inferred,
not yet validated at intermediate intensities. The `E2 06` packet is a
single-color update with a 32-byte column-major mask (MSB = top).

The special paint-entry envelope is taken from the capture, with the sequence
byte allocated directly by the existing client sequence allocator (v0.5.1). The new commands do not call
`upload_frames` or the animation-storage upload API. Whether the controller
internally writes flash is unknown. Do not use this release for continuous
streaming or high-frequency tests. Hardware validation is required; the author
has only tested offline. `play` selects the previously stored animation.

## v0.5.1 — painting entry framing fix

The special 0x41 entry frame no longer probes the normal wrapper or assumes
its first byte is 0x01. Normal commands still use the existing wrapper.
Regression tests cover a normal wrapper starting with 0x40 and confirm the
entry frame is independent of it. Hardware verification is still pending.

## v0.5.2 — captured reset sequence

The previous release sent a synthetic full-black mask immediately after paint
entry. That did not match the phone capture and the user observed a moving line
revealing a previous animation. This release removes the synthetic mask from
`paint-start` and `clear`. Both replay the observed E0 0E 01 reset, wait 0.5 s,
then send the captured 0x41 envelope and wait 0.2 s before accepting painting
commands. Auto-entry uses the same sequence. The purpose of the reset is inferred
from the repeated capture pattern; hardware behavior and persistence remain
unverified. No high-rate streaming. Test `paint-start`, wait, then `state`, then
a single `pixel` before trying other commands.

## v0.5.3 — full captured painting initialization

The complete Android HCI capture shows seven pairs of 508-byte and 21-byte
GATT writes, sharing one sequence number. Earlier releases omitted the first
write. Both writes are now sent via the existing client; the BLE stack must
handle ACL fragmentation. The negotiated ATT MTU must support the 508-byte
value (at least 511). The user's observed MTU is 512. Reset and pixel commands
use the phone's nine-byte envelope rather than the upstream normal wrapper.
All other CLI commands retain the original transport. Entry checks connection
after reset and after the pair; no automatic retry or streaming is added.
Hardware verification remains necessary. The firmware's storage behavior
and intermediate intensity scaling are not yet established.

## v0.6.0 — experimental framebuffer

The user confirmed v0.5.3 painting works on the physical C2 V6 16×16 curtain.
Earlier power-cycle tests restored the previous stored animation instead of
painted pixels. This supports volatile rendering but does not prove that the
firmware never touches flash. This version uses only the existing paint entry
and paint writes, not the stored-animation upload path. Keep initial runs short,
at low brightness, and stop if the display corrupts, disconnects or heats up.
Avoid extended unattended streaming until persistence and reliability are better
understood. All new commands are offline-tested, not physically benchmarked.

### Quick start (inside `curtain shell`)

```text
draw /path/to/image.png --colors 8 --brightness 25
demo ball --fps 3 --seconds 5 --packet-rate 10 --brightness 25
demo matrix --fps 3 --seconds 5 --packet-rate 10 --brightness 25
demo gradient --colors 8 --fps 3 --seconds 5 --packet-rate 10
demo life --fps 2 --seconds 5 --packet-rate 10
benchmark --colors 2 --fps 5 --seconds 5 --packet-rate 10 --full
benchmark --colors 4 --fps 5 --seconds 5 --packet-rate 10 --full
benchmark --colors 8 --fps 5 --seconds 5 --packet-rate 10 --full
benchmark --colors 8 --pattern sparse --fps 5 --seconds 5 --packet-rate 10
play
```

All commands also work as `curtain COMMAND ...` with the existing selection
options/configuration. A standalone command connects once, then disconnects;
the shell retains the connection between commands. `Ctrl+C` stops the operation
and exits the CLI. `play` restores the stored animation. Each renderer starts
with a full synchronization, including black pixels, regardless of prior canvas
contents. It initializes painting only if the session is not already painting.
The first draw is a full refresh; following frames in a single demo or benchmark
are delta updates unless `--full` is set. The transport framing and manual
painting commands from v0.5.3 are unchanged.

`draw` resizes to 16×16 (stretches aspect ratio), composites transparency over
black, and uses Pillow median-cut quantization without dithering. `--colors`
is a maximum for images and a palette size for the full benchmark (including
black); ball, matrix and life use fewer colors as needed. Life always uses two
colors; its simulation is deterministic. `gradient` uses the colored entries
of the palette and therefore needs at least 3 palette entries for movement.

`--packet-rate` is the maximum host paint-write start rate (1–40, default 10),
not an advertised device capacity. No retries or bursts to catch up. Timed
commands accept 1–15 target FPS and 1–30 seconds, default 3 FPS and 5 seconds.
No new frames start after the duration expires; the final frame may take longer
to finish. A palette of 32 at a packet rate of 1 can take about 31 seconds per
full frame. Use low color counts initially. A timed stream skips expired frame
slots rather than buffering old frames. `--full` forces all 256 pixels to be
selected each frame; the `full` benchmark pattern rotates a known palette
across all pixels, while `sparse` moves a single dot. Use `--full` for measuring
worst-case full-screen throughput even if the pattern happens to repeat after
skipped slots. `--pattern sparse` without `--full` measures delta benefits.

Stats count completed host frame submissions, unchanged frames (no writes),
paint writes, selected pixels, missed target frame slots, and GATT payload
volume (46 bytes per paint write, excluding entry and BLE overhead). These
are not physical display FPS or acknowledged frames. Color groups arrive
separately, so tearing and partial frames are possible. There is no known
atomic frame swap or physical frame readback. The first write is immediate;
subsequent writes are paced, so very short averages may exceed the rate cap.
On connection loss, cancel or write error, the renderer discards its cache;
no automatic reconnect or replay. A new renderer resynchronizes on its first
frame. Check the actual display for missing colors and flicker.

### Python API

With an existing, connected and prepared `Session` (see `main.py`):

```python
from curtain_cli.framebuffer import Framebuffer, image_pixels
from PIL import Image

await session.enter_paint()
renderer = Framebuffer(session, brightness=25, packet_rate=10)
with Image.open('image.png') as image:
    await renderer.draw_frame(image_pixels(image, colors=8))
# Or pass 256 RGB triples in row-major order (0,0 through 15,15).
# Keep the same renderer for delta updates.
```

The API requires exclusive use of the session while rendering. If another
command modifies the canvas, invalidate the renderer before drawing again.
If painting mode was exited, explicitly enter it again and invalidate first.
The API does not automatically quantize arbitrary pixel tuples; use a fixed
palette or `image_pixels` for a predictable write budget. No new dependencies.

Run offline tests from the source tree with:

```bash
python -m unittest discover -s tests -v
```


## v0.6.1 — experimental performance testing

The user reported visually good v0.6.0 demos and up to 38.54 host writes/s.
Painting transport and initialization remain byte-for-byte unchanged. No new
hardware claims: the new limits are experimental, not device specifications.

- `--fps` accepts 1–60 (default 3). `--packet-rate` accepts 1–200 (default 10).
- Above 40 writes/s, explicitly add `--experimental-fast`. Timed runs at
  these rates are limited to 10 seconds. Increase in small steps; stop on any
  visible corruption, disconnect, excessive flicker, or heating. Avoid
  prolonged high-rate operation: internal flash activity is still unknown.
- `--palette auto` retains v0.6.0 behavior. `--palette rainbow`, `gray`, or
  `doom` selects a stable palette, with nearest RGB matching and no dithering.
  DOOM palettes allow 2, 4, 8 or 16 colors, including actual black. Gray and
  rainbow allow 2–32. At low brightness some wire colors may merge.
- `--pattern checkerboard`, `stripes`, and `multicolor` add visual stress
  patterns. Some patterns use fewer than the requested number of colors;
  use `--pattern full --full` for a consistent maximum palette workload.
- Latency reports mean, median, nearest-rank P95 and maximum for completed
  host frame submissions, including quantization, encoding, pacing and
  write awaits but excluding source frame generation, initial paint-mode
  entry and waiting for the next target slot. No-op frames are included.
  These values do not measure actual LED display or input-to-display latency.
- The existing latest-due-frame scheduling is retained: expired slots are
  skipped and no stale frame queue is built. A started frame finishes before
  another begins; the last frame can extend beyond the requested duration.

## v0.6.2 — benchmark pattern aliasing fix

The v0.6.1 benchmark indexed periodic patterns by wall-clock frame slot.
When overloaded, skipping a multiple of the palette length could repeat a
frame and make a functioning display look frozen. Benchmarks now advance
one pattern step per completed host frame; demos retain time-based scheduling.
The painting transport and rate limiter are unchanged. A frozen display may
also indicate lost updates; this change alone does not establish device speed.

Start inside the shell with a known-good baseline, then step up only if the
patterns visibly move and no errors occur. Avoid rapid flashing patterns if
anyone nearby is sensitive to flicker.

```text
demo ball --fps 3 --seconds 5 --packet-rate 10 --brightness 25
benchmark --colors 4 --pattern checkerboard --fps 5 --seconds 5 --packet-rate 20 --full --brightness 25
benchmark --colors 4 --pattern checkerboard --fps 10 --seconds 5 --packet-rate 40 --full --brightness 25
benchmark --colors 4 --pattern checkerboard --fps 12 --seconds 5 --packet-rate 50 --full --brightness 25 --experimental-fast
benchmark --colors 4 --pattern checkerboard --fps 15 --seconds 5 --packet-rate 60 --full --brightness 25 --experimental-fast
```

Keep high-rate testing short. Host submissions are not proof of physical LED
updates. Rates above 40 are still experimental; stop if the pattern freezes,
corrupts, or disconnects. Do not proceed to higher rates until the last rate
is visibly verified.

Python integration with a prepared exclusive painting session:

```python
from curtain_cli.framebuffer import Framebuffer, fixed_palette
renderer = Framebuffer(session, brightness=25, packet_rate=40,
                       fixed_palette=fixed_palette('doom', 8))
await renderer.draw_frame(rgb_pixels)  # 256 RGB triples, row-major
```

Use `experimental_fast=True` on the API only if intentionally testing above
40 writes/s. The API caller is responsible for limiting direct draw loops;
`render_for` enforces the timed-run limits. No automatic retransmission.

## CurtainDOOM (v0.7.0 experimental)

Real Chocolate Doom runs locally with ordinary keyboard/mouse and sound. The
CLI captures only its selected X11/XWayland game window with FFmpeg, scales to
16×16, and feeds the existing painting framebuffer. The bridge drops stale
capture frames rather than queueing them. This is an external-display bridge,
not a native engine port. No game assets or WADs are included.

Arch: install `ffmpeg`, `xdotool`, `xorg-xwininfo` from the repositories and
`chocolate-doom` and optionally `doom1-wad` from the AUR (review PKGBUILDs).
Use your own DOOM IWAD or the shareware `doom1.wad`. Find a packaged WAD with
`pacman -Ql doom1-wad | grep -i '\.wad$'`. Run from a desktop terminal with
`DISPLAY` set; KDE Wayland needs XWayland, and the bridge forces SDL X11 for
managed launches. Keep the game window visible, unminimized, and unresized.

```sh
curtain doom --iwad /path/to/doom1.wad --mode mono --seconds 60
```

Focus the game window for keyboard input. Press `+` in game to increase the
view size and hide the HUD if desired. `--crop-hud` instead crops the lower
sixth of the captured window; omit it when the HUD is already hidden.
The managed game process is closed when the bounded bridge run ends or is
interrupted; use attach mode to keep playing in the same game between tests.
For attach mode, launch the game and leave it running, then select its client
window with `xwininfo` in another terminal (click on the game). Use the printed
window ID:

```sh
SDL_VIDEODRIVER=x11 chocolate-doom -iwad /path/to/doom1.wad -window -geometry 640x480w
# In another terminal, with the curtain CLI virtualenv activated:
xwininfo
curtain doom --window-id 0x123456 --mode mono --seconds 60
```

Replace the example ID with the actual nonzero game window ID. Attached games
are never terminated by the bridge. On exit the last frame stays on the
curtain; use `curtain play` afterward if you want the stored animation back.

Modes: `mono` (2 colors, default), `terminal` (black/green), `gray` (4 levels),
`color` (4-color DOOM palette), `color8` (8-color DOOM palette). Adjust
`--threshold` (default 90; lower = more lit pixels) in mono/terminal. The default
20 writes/s and hard maximum 25 writes/s reflect the observed checkerboard
threshold; default FPS 10 is only a target, not a physical measurement. Try
`--mode color --fps 5` for color, or `--mode color8 --fps 2`. Timed runs are
bounded to 120 seconds and may finish a final frame after the deadline. These
longer runs and physical rendering of DOOM are not yet hardware-verified.
No animation-storage upload is used; internal flash behavior remains unknown.
Stop if visual corruption, heating, or disconnects occur. Avoid bright flashing
patterns around anyone sensitive to flicker. Only capture your own game window.


## CurtainDOOM edge mode

Use `curtain doom --mode edge --threshold 70` for a high-contrast outline view intended to make enemies, walls, and doors more legible on the 16x16 curtain. Lower thresholds show more detail; higher thresholds reduce clutter.


### CurtainDOOM v0.7.2 visibility modes

`edge` and `edge-green` capture a 64x64 working image, smooth fine textures, detect gradients, then pool strong edges into a two-color 16x16 frame. `edge-legacy` preserves the v0.7.1 method. `contrast` uses percentile-based luminance adjustment at 16x16. These are image filters, not game geometry or enemy detection.

```sh
curtain doom --iwad /usr/share/doom/doom1.wad --mode edge --threshold 70 --fps 8 --packet-rate 20 --seconds 120 --preview
```

`--preview` prints a monochrome text representation of submitted RGB frames at most once per second; it is not a readback from the LEDs. Use `--crop-hud` only if the HUD is still visible. Existing capture modes and painting protocol are unchanged.


## Custom CurtainDOOM modes

- `--mode curtain`: custom structural renderer with center-weighted edges and sparse red accents.
- `--mode curtain-green`: same renderer in single-color green for maximum readability and lower color-group churn.

Recommended starting command:

```bash
curtain doom --iwad /usr/share/doom/doom1.wad --mode curtain-green --crop-hud --threshold 80 --fps 8 --packet-rate 20 --seconds 120 --preview
```

## v0.9.0 — native engine renderer (experimental)

This is the first actual engine modification, not a screenshot filter. The
`engine/` directory contains original GPL-2.0-or-later C renderer code, a hook
installer, and a build script targeting upstream Chocolate Doom 3.1.1. The build
script downloads the upstream GPL source into a separate user-owned checkout
and compiles a separate executable; it does not replace system Chocolate Doom.
No WAD or upstream binary is bundled. Use your existing lawful IWAD.

On Arch Linux, with an up-to-date system:

```
sudo pacman -S --needed base-devel git cmake sdl2 sdl2_mixer sdl2_net
bash curtain-cli/engine/build.sh
curtain doom-native --engine ./chocolate-doom-curtain/build/src/chocolate-doom \
  --iwad /usr/share/doom/doom1.wad --style outline --fps 5 \
  --packet-rate 20 --seconds 120 --preview
```

Run the command from the parent project directory. `--style solid` fills
walls instead of outlining them. The game starts in E1M1 by default; use
`--episode` and `--map` to change levels, or `--doom2 --map N` for Doom II.
The regular game window provides input/sound and stays open while the bridge
runs. Focus it. The bridge stops the game at session end or Ctrl+C. Use
`curtain play` afterward if you want to restore the stored animation.

Native renderer: 16 horizontal rays trace live sector transitions and vertical
openings; 16 vertical samples per ray check wall and plane occlusion. Black is
background, white is geometry/aim, yellow is blocked two-sided passages, red is
shootable living objects (including barrels) and missiles, green is collectible
objects. Actor shapes are approximate projected bounding boxes, not native
sprites. Texture-masked grates, sky, exact sprite occlusion and unusual sector
geometry are simplified; yellow is not a universal door detector. The preview
shows these colors as space, #, !, E, G. Frames are written atomically in a
private temporary directory; the Python bridge samples the latest frame only.
No FFmpeg, stored animation uploads, or modification of game simulation.

The C renderer exports at most about 12 frames/sec. The BLE bridge defaults to
5 target frames/sec and 20 writes/sec, with the 25 writes/sec hard limit kept.
Five changing color groups imply a theoretical ceiling of 4 full updates/sec
at the default rate; delta rendering can improve that. These are host counts.

Validation: Python unit tests, C geometry test against mock engine structs,
and patch insertion test. Full upstream compilation and physical display were
not available in the development environment. Build/test locally first.
To run the C test independently:

```
cc -std=c99 -Wall -Wextra -Werror -Iengine/tests engine/tests/test_render.c -lm -o /tmp/curtain-test
/tmp/curtain-test
```
