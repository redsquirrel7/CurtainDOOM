# CurtainDOOM

**Real DOOM. 256 LEDs. Bluetooth.**

CurtainDOOM is a Linux CLI and a custom Chocolate Doom renderer for a compatible 16×16 Surplife C2 V6 LED curtain. The engine renders simplified world geometry and live objects directly into a 768-byte RGB framebuffer. No screen capture is needed in native mode. The normal game simulation, input and sound remain in Chocolate Doom.

**1.0.0rc1 — release candidate.** The v0.9 native renderer was successfully built and played on one physical curtain. The new HUD, map and desktop control-only mode need real-engine and hardware confirmation. The developer environment cannot fetch the full upstream tree. This is a source release, not a claim of universal device compatibility.

## What you see

| LED color | Meaning |
| --- | --- |
| Black | Background / depleted bar |
| White | Walls, aiming dots, weapon, remaining ammo |
| Yellow | Doors or blocked portals; medium health; gun-blast cue |
| Red | Threats, projectiles, damage side markers, low health |
| Green | Pickups, healthy health bar, player marker on map |

The bottom row is a ten-pixel health bar, a blank divider, then a five-pixel ammo bar relative to current weapon's maximum ammo. Melee weapons show no ammo. Health above 100 is displayed as full. Damage adds four steady red side markers while the game's damage counter is active. The weapon cue uses the current weapon and actual engine gun lighting; brief effects may be missed at the physical refresh rate. Tab toggles the normal engine automap; the curtain shows a local, player-up view of already discovered, non-hidden map lines, at 32 world units per LED. The top is forward. It is not a full-map view and does not reproduce all vanilla map options. Some portals are yellow without being usable doors; secret doors are not deliberately identified.

## Hardware and constraints

- Tested family: Surplife C2 product 0x00C2, V6, 16×16, controller on the left, ATT MTU 512. No compatibility claim for other variants.
- Linux with BlueZ and Python 3.11+, Pillow, Bleak 3.x, and the reference library below.
- Native gameplay defaults to 5 target FPS and 20 paint writes/s; the hard limit is 25 writes/s and a 120-second session. Five full-frame color groups at 20 writes/s imply 4 FPS before overhead; delta updates can be faster.
- No animation upload in native gameplay. Power cycling one tested unit restored its stored animation, but internal flash activity remains unknown. Stop on missed updates, flicker, disconnections or overheating. Avoid flashing patterns around sensitive viewers.
- Only select curtains you own or are authorized to control. No cloud accounts or remote control service. No game WAD or proprietary app binary included.

## Install (Arch Linux example)

Clone this repository into a folder named `curtain-cli`, then run the rest from the folder that contains it:

```sh
git clone https://github.com/redsquirrel7/CurtainDOOM.git curtain-cli
sudo pacman -S --needed python bluez bluez-utils base-devel git cmake sdl2 sdl2_mixer sdl2_net
mkdir -p reference
git clone https://github.com/oliv3r/ha-surplife-ble.git reference/ha-surplife-ble
git -C reference/ha-surplife-ble checkout 88b659b8bcff8f5223bf5bfc354f2c87056adeba
# Only for confirmed 16x16 hardware; verify the original line before editing.
grep -n '^GRID = ' reference/ha-surplife-ble/custom_components/surplife_ble/core/curtain_c2.py
sed -i 's/^GRID = 20$/GRID = 16/' reference/ha-surplife-ble/custom_components/surplife_ble/core/curtain_c2.py
python -m venv reference/ha-surplife-ble/.venv
source reference/ha-surplife-ble/.venv/bin/activate
python -m pip install -e ./reference/ha-surplife-ble
python -m pip install -e ./curtain-cli
curtain --version
curtain scan
```

The CLI reuses the pinned reference library (not bundled). The installation commands for a fresh machine have not been end-to-end tested in the release environment. If you already have a working reference venv and configuration, retain them and only install the updated CLI with `python -m pip install --no-deps -e ./curtain-cli`.

Copy `config.example.toml` to `~/.config/curtain/config.toml` **only if you do not already have a config**. Set your own device address, adapter if needed, and grid. The example does not approve any real hardware. Turn off the phone app's connection before using the CLI. Try `curtain state` and then `curtain shell`, `fill red`, `clear`, `play` on your own device.

## Build the native engine

```sh
bash curtain-cli/engine/build.sh ./chocolate-doom-curtain-1.0
```

This checks out Chocolate Doom 3.1.1 into a separate directory, inserts the native rendering hooks, and builds the `chocolate-doom` executable. It does not replace the system game. Keep a working older build separately. The patched engine is required for the new map/HUD/desktop options; an older engine may silently ignore those options.

Use your own lawful DOOM IWAD, shareware episode, or compatible game data (e.g. Freedoom). Replace the example path with the actual WAD path. No game assets are distributed here.

```sh
curtain doom-native \
  --engine ./chocolate-doom-curtain-1.0/build/src/chocolate-doom \
  --iwad /usr/share/doom/doom1.wad \
  --style outline --skill 1 --fps 5 --packet-rate 20 \
  --seconds 120 --preview
```

Focus the game window; controls come from your Chocolate Doom settings. Default classic controls commonly include arrow keys, Ctrl to fire, Space to use, Tab for automap. Start with the normal window visible. Once the new HUD and automap work, append `--curtain-only` to blank normal desktop gameplay (menus, pause, intermission, transitions may remain visible). Keep the window focused and unminimized. Append `--intro` for a temporary green scrolling title before starting the game. Use `--classic` to disable the first-person HUD for comparison, or `--style solid` for filled walls. `--episode`, `--map`, `--doom2`, and `--skill` select the level/game difficulty.

Ctrl+C or the session timeout ends the managed game. `curtain play` restores the previously stored animation. The terminal preview is submitted data, not a physical LED readback. No changes to game rules, input or network play are intended.

## Architecture

```text
Chocolate Doom 3.1.1
  world geometry / sectors / live actors / HUD / discovered automap
    -> native C 16x16 renderer -> atomic RGB frame in private temp directory
    -> latest-frame Python bridge -> delta color grouping -> paced BLE writes
    -> 16x16 curtain
```

Renderer limitations: coarse ray sampling, approximate actor silhouettes, simplified masked textures and complex sector geometry, no complete status messages, keys or end-of-level UI on the curtain. The native producer avoids writing duplicate frames, and the bridge does not queue old frames. The screen-capture `curtain doom` command remains available with FFmpeg/X11 dependencies but is much less readable. All ordinary curtain controls remain available (`curtain --help`). See [protocol notes](docs/protocol.md) and [historical notes](docs/development-history.md).

## Tests

```sh
cd curtain-cli
python -m pip install Pillow
python -m unittest discover -s tests -v
cc -std=c99 -Wall -Wextra -Werror -Iengine/tests engine/tests/test_render.c -lm -o /tmp/curtain-test
/tmp/curtain-test
```

Python tests use mocked sessions; C tests use stand-in engine structs. They do not replace a real engine build and visual testing. The CI runs these tests without hardware or WAD files.

## Research & Technical Whitepaper

CurtainDOOM started as an investigation into the Bluetooth
protocol used by a Christmas LED curtain and evolved into
a custom 256-pixel renderer for DOOM.

The whitepaper documents the reverse engineering process,
protocol discoveries, performance benchmarks, failed
experiments, and final implementation.

**Author:** Squ1rr3l

- [Read the whitepaper](docs/CurtainDOOM_Whitepaper.md)
- [Download the PDF](docs/CurtainDOOM_Whitepaper.pdf)

## Credits and licensing

CurtainDOOM is built on other people's work:

- **[Chocolate Doom](https://github.com/chocolate-doom/chocolate-doom)** (GPL-2.0-or-later), the DOOM source port by Simon Howard and contributors, based on the DOOM source code released by id Software. `engine/build.sh` fetches it and `engine/patch_engine.py` adds the curtain renderer.
- **[ha-surplife-ble](https://github.com/NathanBland/ha-surplife-ble)** by Nathan Bland (MIT): the Surplife/IOTBT BLE protocol library and Home Assistant integration that every curtain command in this CLI goes through. CurtainDOOM is a layer on top of it and doesn't bundle it.
- **[oliv3r/ha-surplife-ble](https://github.com/oliv3r/ha-surplife-ble)**, the fork with C2 curtain support by Olliver Schinagl, pinned in the install steps above.
- The upstream projects credited in ha-surplife-ble's `NOTICE.md` (`flux_led`, `led-ble`, `magichome2-ble`, `lednetwf_ble`), whose documented MagicHome2 transport it builds on.
- **[Surplife smartcurtain notes](https://gist.github.com/marcelrv/36f9d2c66a273289211cc5fa73b00018)** by marcelrv: community protocol observations.

Not affiliated with or endorsed by id Software, the DOOM rights holders, Surplife or the curtain manufacturer. No trademark rights are granted.

**License:** CurtainDOOM's own code is GPL-2.0-or-later (see `LICENSE` and `NOTICE`). Upstream code and dependencies keep their own licenses; the build script fetches them instead of including them, and no game assets or WADs are distributed.
