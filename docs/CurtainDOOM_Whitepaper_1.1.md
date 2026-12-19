# CurtainDOOM
## Reverse engineering a Bluetooth Christmas light curtain and getting DOOM to run on it

**Author: Squ1rr3l**  
**Hacker Bootcamp | Technical whitepaper | December 2026 | Revision 1.1**  
**Project version: Curtain CLI 1.0.0rc1 / Chocolate Doom 3.1.1 (modified)**

### Abstract

This started with a 16×16 Christmas LED curtain and a pretty simple question: could I get it to display something other than what was available in the phone app? I wanted to control it from my Arch Linux laptop, upload my own images, and display text without depending on the app. Once those things worked, I figured I might as well try playing DOOM on it.

I built on existing work for Surplife-compatible lights, captured Bluetooth traffic from my phone, and worked through the native text and pixel-painting commands. Painting turned out to be the important part. It gave me a way to update groups of LEDs without going through the stored-animation upload process. I used that to build a framebuffer, test how fast the curtain could handle updates, and eventually feed it real-time frames from DOOM.

Simply shrinking the game down to 256 pixels looked terrible. The fix was to add a renderer to Chocolate Doom that uses the actual game geometry and objects instead of trying to make sense of a screenshot. It worked considerably better. I still wouldn't want to play through an entire level using nothing but the curtain, but I got real DOOM running on a Christmas decoration.

**Results:** 256 individually addressable LEDs; a reliable 20-25 paint writes/sec in my full-frame checkerboard tests; 92 passing Python tests in the release candidate, plus standalone C tests.

**Keywords:** BLE, reverse engineering, GATT, framebuffer, raycasting, embedded displays, DOOM.

## 1. The setup

The curtain itself is a display, not a computer running the game. The DOOM engine runs on my laptop. All the experiments in this paper were done on hardware I own.

| Component | What I used |
|---|---|
| LED curtain | Surplife-compatible IOTBT, product 0x00C2, firmware V6, 16×16, controller on the left |
| Laptop | Arch Linux, KDE, BlueZ, Python and Bleak |
| Bluetooth adapter | TP-Link UB500, hci1 during testing |
| Phone | Motorola ThinkPhone, Surplife app, Android Bluetooth HCI snoop logging |
| BLE transport | GATT, negotiated ATT MTU of 512 bytes |
| Software | Patched Surplife reference library, Pillow, Bleak, Wireshark, FFmpeg for early gameplay capture |
| Game engine | Chocolate Doom 3.1.1, a separate modified source checkout, and my own lawful IWAD |

My approach was to perform a known action in the phone app, capture the traffic, compare commands, reproduce them from Linux, and watch the actual LEDs. I didn't want to call something working just because my script reported success. The HCI captures were reassembled at the L2CAP level to separate real application writes from transport fragments. [1-6]

This is a sample size of one curtain. I haven't measured physical LED refresh latency, long-term reliability, or the exact RF conditions for each run. Firmware behavior and compatibility with other models are still open questions.

---

## 2. Getting basic control of the curtain

### Starting with existing research

There was already a community implementation for the C2 curtain in the `ha-surplife-ble` project. That saved me quite a bit of work. I didn't reverse engineer its stored-animation protocol from scratch, and that part of the project deserves credit to the people who did.

The first problem was that the existing implementation assumed a 20×20 curtain. Mine was 16×16. Changing the grid size to 16 brought the frame size down to 256 pixels, or 512 bytes of uncompressed HSV16 image data. The reference encoder already handled the packed colors, raw LZ4 compression and column-major pixel order. With the controller on the left, my first 16×16 test image displayed exactly the way it was supposed to. [1, 2, 7]

I could upload PNGs, GIFs and even text rendered as an animation. The controller acknowledged the upload steps, and stored content survived a power cycle. This is great for artwork and scrolling messages, but repeatedly replacing an animation isn't something I want to do for a game. There's a potential flash-wear problem, so the CLI requires an explicit `--flash` flag to replace stored media and retains a conservative limit of 128 frames.

### Why everything took so long

Even a simple color command initially took about 14 seconds. Shortening the Bluetooth scan got it down to about six seconds. I eventually kept the BLE connection open in an interactive shell, and changing colors became practically instant from my perspective. The actual command wasn't the bottleneck in those early tests; discovery and connection setup were.

The CLI gained device discovery, explicit device selection and the option to auto-connect to the first approved curtain. I also added checks for the supported product and confirmed matrix size before enabling painting.

### Native text instead of a GIF

The phone app displayed text almost immediately, so I suspected it wasn't uploading a whole scrolling animation. HCI snoop captures confirmed that the app sends character bitmaps separately from the playback settings.

| Command or field | What I found |
|---|---|
| E2 04 | Bitmap data: 4 fixed bytes plus 15 bytes per character; six 16-bit bitmap columns, a color word and a length marker |
| E2 05 | 16-byte application payload for playback settings, including animation, speed and brightness |
| Color | 9-bit hue and 7-bit saturation in the implementation; global text intensity |
| Animations | Fixed, twinkle, left/right and up/down scrolling |
| Styling | Background color, gradients and controller presets |

I reused observed glyphs and generated missing ones with a small font. I tested the colors, animation directions, fixed and twinkle modes, gradients and backgrounds against the physical curtain. By v0.4.0, native text was the default, with the original flash-based text command still available as a fallback. [2, 3]

The difference in response time was a big improvement. There's no need for a stored-animation upload every time I change a message. That doesn't prove the controller never touches internal storage, and I haven't worked out the meaning of every byte in the text configuration.

---

## 3. Reverse engineering pixel painting

This was the feature I really needed. In the Surplife app's DIY mode, I could tap a pixel and see it change immediately. If I could reproduce that from Python, there would be no need to upload a complete animation for every frame of a game.

The BLE service used for these lighting commands was FFFF. FF01 supports writes and writes without response; FF02 provides notifications. I also found a secondary FE00 service, but it wasn't needed for rendering. The negotiated ATT MTU was 512 bytes.

A paint update is an E2 06 command with a 37-byte application payload, or 46 bytes in the GATT characteristic value including the application protocol envelope. It contains the color and a 256-bit selection mask. The mask is organized as sixteen column words; the high bit selects the top LED. More importantly, I could select any number of LEDs that needed the same color and update all of them with one write. [4, 6]

### The part that didn't work

My first attempt to enter painting mode didn't do what I expected. Instead of showing the pixels I was sending, the curtain would run a weird line across itself and gradually reveal the old HELLO WORLD animation. Sometimes the BLE connection would just drop.

I took a Linux Bluetooth trace to see if that was a connection problem. It showed an advertising RSSI of -86 dBm, a 420 ms connection supervision timeout, and a disconnect with reason 0x08 about 467 ms after the final short entry write. Weak signal strength was one possible factor, but that didn't explain everything: normal color commands still worked. [5]

A more complete capture from the phone finally showed what I was missing.

| Reassembled ATT write | Original capture | Complete capture |
|---|---:|---:|
| All writes | 40 | 47 |
| Paint data (46 bytes) | 23 | 23 |
| Long entry (508 bytes) | 0 | 7 |
| Short entry (21 bytes) | 7 | 7 |

The short command I was sending was only the second part of the initialization sequence. The successful app session sent a long entry write followed by the short one. Once I reproduced the pair and kept the transport sequence consistent, painting worked on my hardware (v0.5.3). [4, 5]

That was a good reminder to look at the entire application transaction rather than assume the last packet was the whole command. A complete trace was more useful here than changing timing or trying random values. I still can't say for certain what caused the controller to disconnect.

### Is painting temporary?

I painted a simple drawing and unplugged the curtain. When I powered it back up, it displayed the previously stored animation rather than my painting. That tells me the paint canvas behaves differently from stored animation data. It does not tell me exactly what the firmware is doing with flash internally.

---

## 4. Building a framebuffer

Now that I could paint individual pixels, the next step was to make the curtain act like a display. I didn't want to issue 256 individual commands every time I drew an image. The selection mask gave me a much better option.

The Python framebuffer takes a regular 16×16 RGB image and converts its colors into the wire format. Black is normalized so that different zero-intensity values don't result in unnecessary writes. It then compares that image with the last frame successfully submitted to the device, groups changed pixels by their encoded color, and sends one mask per group. The first frame includes all 256 locations, including the ones that should be off. [6]

**Figure 1. Framebuffer update path**

```text
16×16 RGB frame
    -> encode colors and compare with last submitted frame
    -> group changed pixels by color
    -> build one selection mask per color
    -> pace BLE writes to the curtain
```

For example, if 50 pixels need to become green, I don't need 50 writes. They can all be selected in one green mask. If part of a frame stays the same, I don't need to send it at all.

There are a few important details in the implementation. The session paces writes using a monotonic clock, finishes a color-mask frame before starting another, and invalidates its cached state after an exception or disconnect. It doesn't retry a failed frame automatically. If the next frame is late, the render loop works on the newest due frame rather than letting old frames pile up in a queue.

There is no known atomic frame swap or pixel readback. Different colors are submitted separately, so the physical curtain can briefly show a partially updated image. The cache describes what the host submitted, not what every LED is guaranteed to be doing.

### The cost of each color

If R is the number of paint writes I allow per second and C is the number of changed color groups in a frame, the approximate upper limit is:

**Host FPS ≈ R / C**

This assumes negligible overhead and no dropped writes. At 20 writes/sec, a 46-byte update accounts for 920 bytes/sec of GATT value data, before ATT, L2CAP, radio and initialization overhead. The 768 bytes that make up the original RGB framebuffer are not sent as one packet.

| Changed color groups per frame | 20 writes/sec | 25 writes/sec |
|---|---:|---:|
| 2 | 10.0 FPS | 12.5 FPS |
| 4 | 5.0 FPS | 6.25 FPS |
| 5 | 4.0 FPS | 5.0 FPS |
| 8 | 2.5 FPS | 3.125 FPS |

This explains why a bouncing ball or a two-color animation can be fairly quick, while a colorful full-screen image is slower. For DOOM, I wanted a small, stable palette rather than dithering or wasting writes on slightly different shades. These numbers are theoretical host limits, not measured LED frame rates.

---

## 5. How fast can the curtain actually go?

I made a few simple demos to test the framebuffer: a bouncing ball, Matrix-style rain, a moving gradient and Conway's Game of Life. All of those made it easy to see whether the curtain was capable of drawing something animated in real time.

Then I tried pushing it harder with full-frame checkerboard benchmarks. That turned out to be a better stress test than a ball moving across a black screen because every frame changes all the pixels and requires four color-mask writes.

One early benchmark had a bug: when the scheduler skipped frame slots, a repeating pattern could alias and appear stationary even though writes were still being sent. I fixed that in v0.6.2 so that the pattern advanced with each processed frame. The high-rate freezing still happened after the fix. [2, 6]

| Test / configured write rate | Host writes/sec | Host FPS | What I saw |
|---|---:|---:|---|
| Ball, 10/sec | 6.00 | 3.00 | Worked perfectly |
| Checkerboard, 20/sec | 19.77 | 4.94 | Worked well |
| Checkerboard, 25/sec | Not logged | Not logged | No problems |
| Checkerboard, 30/sec | Not logged | Not logged | Laggy |
| Checkerboard, 35/sec | Not logged | Not logged | Frozen |
| Checkerboard, 40/sec | 38.48 | 9.62 | Frozen |
| Checkerboard, 50/sec | 47.21 | 11.80 | Frozen |

The host processed 25, 49 and 60 frames in the checkerboard tests at 20, 40 and 50 writes/sec. The corresponding mean frame submission latencies were 194.81, 102.96 and 84.03 ms. Those times include host pacing but not physical LED refresh, game capture or initial painting setup.

The really interesting result was at 40 writes/sec. The software reported 196 writes and 12,544 pixels selected, but the display wasn't changing. Fill and clear still worked afterward, so I couldn't call it a full controller lockup. Trying bursts at 40 writes/sec with more time to recover between frames was laggy too.

Some of the earlier demo results looked better at higher rates. Matrix reported 38.54 writes/sec and 7.71 host FPS; Game of Life reported 30 writes/sec and 15 host FPS. Both looked pretty good to me, but they make different changes than the checkerboard, and I didn't instrument the visible output.

My practical limit for DOOM is now 20 writes/sec by default, with a maximum of 25. At 30 I started seeing lag in the full-frame test, and at 35 or above it stopped updating visibly. I don't know whether it's a BLE queue, the controller's processing speed or something else in the firmware. I wouldn't present these numbers as a universal speed limit for Bluetooth or even all Surplife devices.

---

## 6. The first version of CurtainDOOM

At this point I had a 256-pixel display that could accept frames from the laptop. Naturally, the next thing to try was DOOM.

The first version launched Chocolate Doom and used FFmpeg to capture its X11/XWayland window. A 30 FPS capture stream was reduced to 16×16, quantized to a small palette and passed to the painting framebuffer. The game itself kept running normally, with the usual controls and sound. The slower BLE rendering happened independently.

It worked! I could see the curtain reacting to the game in real time. The problem was that I had absolutely no idea what I was looking at without looking at the monitor. A normal 320×200 DOOM image has 64,000 pixels. The curtain only has 256, so I was throwing away 99.6% of the pixels (a 250:1 reduction), even before reducing the colors. Window scaling doesn't solve that problem. [2, 6]

I tried quite a few ways to make the output more recognizable.

| Release | What changed | Result on the curtain |
|---|---|---|
| 0.7.0 | Area downsampling; mono, green, grayscale and fixed palettes | Game ran, but hard to recognize |
| 0.7.1 | Sobel-like edge detection after shrinking to 16×16 | Didn't look much different |
| 0.7.2 | 64×64 intermediate image, smoothing, gradient pooling, adaptive contrast | Still hard to recognize |
| 0.8.0 | Brightness and edge scores, center weighting and red-dominance cues | Actually looked worse |
| 0.9.0 | Direct rendering of game geometry and actors | Much easier to recognize |

### Why the filters weren't enough

Edge detection seemed like a great idea. Keep the lines, get rid of the textures, and maybe the walls and doorways will stand out. Unfortunately, shrinking the image first loses a lot of the edges I wanted in the first place. Doing the edge detection at a higher resolution helped keep thin lines around, but it also kept details that don't matter for navigation. Boosting contrast has the same problem.

Red pixels could be a monster, a projectile, a wall texture or some other effect. A screenshot filter has no way of knowing which is which. My synthetic image tests could pass while the actual result was still useless on the curtain.

I eventually decided to quit trying to fix DOOM's rendered image. The engine already knew where the walls were, where the player was facing and where the monsters were. Why not use that information directly?

---

## 7. A renderer specifically for 256 LEDs

Version 0.9.0 was the first version where I modified Chocolate Doom itself. The C renderer plugs into the engine's rendering path and generates its own 16×16 output. The normal game rules, collision, input, AI, maps and sound are unchanged. It isn't a recreated DOOM-like game or a video filter. It's another way of drawing the actual game being played. [2, 6, 8]

### Drawing the world

The renderer casts 16 horizontal rays from the player's viewpoint. It sorts intersections with map lines by distance, then uses 16 vertical samples for each ray to check sector floor and ceiling heights.

An open boundary into another sector lets a ray continue through to the geometry behind it. Occluding surfaces stop the relevant samples. The outline mode uses boundaries of visible surfaces instead of filling in every wall pixel; solid mode fills those wall samples. A close-wall marker helps when the player faces a wall that fills the view. The ray search distance is limited to 2,048 game-world units.

Objects are drawn using their positions, radii and heights from the live sector object lists. A depth comparison against the world and earlier objects helps keep things behind a wall from showing up in front of it. Small visible objects can occupy at least one LED when the sampling allows it. These are approximate silhouettes, not the original sprites.

| Color | What it represents |
|---|---|
| Black | Empty view/background |
| White | Walls and aiming dots |
| Yellow | Blocked passages or recognized manual doors |
| Red | Threats, projectiles and shootable barrels |
| Green | Collectible items |

A yellow passage isn't guaranteed to be a door the player can open, and not every red pixel is a monster. The center aiming dots are drawn only where the cells are otherwise empty.

### Getting frames out of the engine

**Figure 2. Native display path**

```text
Chocolate Doom: geometry, player state and live objects
    -> C renderer: 16×16 RGB (768 bytes)
    -> atomic frame file in a private temporary directory
    -> Python bridge: latest frame, color groups and delta updates
    -> paced BLE paint writes
    -> 256 LEDs
```

The C code writes to a temporary file and atomically renames it to avoid the Python side reading a half-written frame. Python checks the size, palette and file version, picking up only the latest frame. The release candidate also suppresses duplicate engine frames.

The producer normally exports at up to roughly 12 frames/sec. The bridge targets 5 FPS at 20 writes/sec; actual visible refresh depends on the number of changed colors. Native mode requires neither screen capture nor a network service.

This was the first time I could look at the curtain and actually see the walls and openings in relation to what was on my computer. It finally started looking like I was playing a game instead of watching random flashing pixels.

---

## 8. What is in the 1.0 release candidate?

Once the basic geometry renderer worked, I wanted to put a bit more useful information on the display. With only 256 LEDs, a full DOOM status bar wasn't going to fit, so I went with a minimal HUD and a player-centered map. The five-color palette stayed the same to keep the BLE write cost manageable.

| Feature | Implementation |
|---|---|
| Health | Bottom-left 10 LEDs. Green above 50, yellow from 26-50, red at 25 or below; capped at 100 |
| Ammunition | Bottom-right 5 LEDs, relative to the equipped weapon's maximum ammo; no ammo bar for melee |
| Damage | Four red side markers while the game's damage counter is active |
| Weapon and firing | Minimal weapon silhouette; yellow firing cue based on actual engine gun lighting |
| Automap | Tab switches to a local player-up map of discovered, non-hidden lines; 32 world units per LED |
| Other options | Scrolling startup title, skill selection and a mode that blanks the normal desktop gameplay view |

For example, the HUD at 80 health and 60% ammo capacity looks like this across the bottom row:

```text
GGGGGGGG..|WWW..
```

G is green health, W is white ammo, dots are unlit LEDs and the separator is also unlit. That is a drawing of the intended layout, not a readback from the curtain. Very brief firing effects may also be missed between updates.

### Testing and expectations

The release candidate passed 92 Python tests and the standalone C renderer tests. Those tests cover formatting, discovery policy, frame scheduling, geometry, open/closed passages, actor occlusion, item colors, the HUD, combat cues and discovered map lines. They use mocked BLE sessions and stand-in engine structures; passing them does not prove every real map will render correctly.

I built and ran the native engine on my laptop and confirmed the release candidate worked. The full patched game was not independently rebuilt in the separate test environment used to prepare the original paper. Not every new HUD and map feature was individually verified on the physical display. [2, 6]

Could I finish E1M1 with the monitor turned away? Honestly, probably not. With the monitor next to the curtain I can see what the LEDs are representing, and it's far better than the screenshot versions. Just looking at the curtain is a different story. The resolution simply isn't there to make everything obvious. I didn't complete E1M1 using only the curtain, and I'm not going to claim that I did.

That was never the main point of the project anyway. I got DOOM to run on a Christmas LED curtain, and I'm pretty happy with that.

---

## 9. Reproducing the results and what comes next

The source release includes the CLI, the Chocolate Doom renderer, build and installation instructions, an example configuration, upstream credits and regression tests. To reproduce my setup, use the instructions for a confirmed 16×16 C2 V6 curtain, the matching reference library, a compatible Bluetooth adapter and your own lawful IWAD. Keep a copy of your working version before upgrading.

Start by checking basic color control, upload a test image once, and verify temporary drawing before launching the game. I recommend leaving the normal game window visible and using outline mode, skill 1, a target of 5 FPS and 20 writes/sec for native DOOM. The release candidate caps native sessions at 120 seconds and 25 writes/sec. Use the play command afterward to restore the stored animation. [6]

There are still quite a few things I'd like to know if I revisit this project:

- **Actual LED latency and frame rate.** Use synchronized high-speed video or a photodiode to compare software timestamps with what the curtain displays.
- **What causes the freezes.** Test color-group count, the number of selected pixels, packet spacing and RF conditions separately.
- **Storage behavior.** Find out what the controller writes internally instead of relying solely on the power-cycle test.
- **Other curtains.** Repeat the protocol and mapping tests on other firmware releases and grid sizes.
- **Rendering.** Profile map complexity, export overhead, overlapping actors and the simplified vertical geometry and masked textures.
- **Playability.** Test navigation, pickups, aiming and level completion without a desktop view. Try other HUD symbols and automap scales.

There are no complete key indicators, full status messages or intermission screens on the curtain. The renderer simplifies the game's geometry, and every new HUD element takes up space that could otherwise show the world. More colors would help communicate information but cost additional writes. The biggest limitation is still the physical resolution.

### Publication

I'm holding off on publishing this to GitHub until I've cleaned up my account and reviewed the project history. The proposed license is GPL-2.0-or-later, subject to reviewing the upstream licensing requirements. The release candidate includes a proposed offline CI workflow, but remote CI and public publication haven't happened yet.

The game WADs, proprietary app binaries, unredacted Bluetooth captures and personal device identifiers aren't included in the paper or intended for redistribution. If you try this yourself, use hardware you own or have permission to work with. Stop if the display freezes, flickers excessively, overheats or disconnects; keep flashing effects away from anyone sensitive to them.

### Conclusion

I started out wanting to put my own Christmas pictures on a curtain. Existing community work got me through the first image upload. Bluetooth snoop captures got native text working and eventually unlocked temporary pixel painting. A framebuffer and some benchmarks showed what the controller could actually handle. Finally, modifying the DOOM renderer gave me a much better image than any of the screenshot filters.

The biggest lesson for me was that there was a point where making the image smaller was the wrong problem to solve. Using the game state to decide what was worth drawing made all the difference.

And yes, it runs DOOM.

---

## Appendix A. Development history

| Release | Main change |
|---|---|
| 0.1.0 | Standalone CLI, discovery and approved-device selection, stored image/animation uploads |
| 0.2-0.4 | Native text, animation styles, backgrounds and gradients |
| 0.5.0-0.5.3 | Pixel-painting protocol; corrected missing entry write |
| 0.6.0-0.6.2 | Framebuffer, palette choices, write pacing and benchmark aliasing fix |
| 0.7.0-0.8.0 | DOOM window capture, edge detection and visibility filters |
| 0.9.0 | Native ray/sector/object renderer; verified on the curtain |
| 1.0.0rc1 | HUD, automap, combat cues and release preparation |

## Appendix B. Research notes and references

[1] Original project terminal transcript, `Pasted markdown.md`. Reference integration inspection and 16×16 grid adaptation, December 2026.

[2] CurtainDOOM development conversation, hands-on hardware observations and CLI benchmark transcripts, December 2026. Includes color and painting tests, power-cycle behavior, throughput thresholds and game-rendering feedback. Measurements not recorded in the original logs are left unspecified.

[3] Android Bluetooth HCI snoop captures: `curtain-native-text.log`, `gradientandsuch.log`, `morenativetext.log`. Reassembled ATT write counts: 31, 45 and 38, respectively. Native bitmap and playback commands identified in the traces. Private captures.

[4] Phone painting captures: `pixel-painting.log` and `pixelpaintingcomplete.log`. The comparison of reassembled ATT writes in Section 3 comes from these two traces. Private captures.

[5] Linux Bluetooth monitor traces: `cli-paint-debug.txt` and `cli-paint-debug.btsnoop`. Used to examine the disconnect reason, advertising RSSI and supervision timeout.

[6] Local source archives, v0.1.0 through v1.0.0rc1. Relevant files: `docs/protocol.md`, `docs/development-history.md`, `README.md`, `curtain_cli/painting.py`, `native_text.py`, `framebuffer.py`, `doom.py`, `native_doom.py`, `engine/curtain_render.inc`, and the build scripts and tests. Release candidate test rerun: 92 Python tests and the standalone C suite, December 13, 2026. Historical releases were not all independently rerun.

[7] oliv3r and contributors, *ha-surplife-ble*. Reference commit: `88b659b8bcff8f5223bf5bfc354f2c87056adeba`. https://github.com/oliv3r/ha-surplife-ble. Additional community protocol notes: https://gist.github.com/marcelrv/36f9d2c66a273289211cc5fa73b00018.

[8] Chocolate Doom contributors, *Chocolate Doom*, version 3.1.1. https://github.com/chocolate-doom/chocolate-doom. Original DOOM engine by id Software. Upstream links and version numbers correspond to the original project records.
