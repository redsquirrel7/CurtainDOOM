# Local display protocol notes

These observations are from an owned C2 V6 16×16 curtain. They are experimental and not an official vendor specification. Use only on authorized devices; other hardware may behave differently.

- GATT service FFFF, FF01 writes, FF02 notifications (Bluetooth base UUID). Secondary FE00 service is not used for painting. ATT MTU 512 was observed.
- Painting entry uses the reset and paired transport frames implemented in `curtain_cli/painting.py`. Do not replace the entry sequence with animation upload commands. It is distinct from the normal stored-media path.
- The E2 06 paint payload is 37 bytes: command (2), packed hue/saturation and independent intensity (3), selection mask (32). The mask contains sixteen big-endian column words, MSB at the top. The framebuffer accepts row-major RGB and encodes masks; each paint write sets all selected pixels to the same color. Zero intensity is normalized to black.
- The framebuffer compares the actual encoded wire colors, groups changed pixels by color, paces packets, and invalidates its host-side cache on errors. It has no physical readback and never claims display acknowledgement. The latest-frame bridge drops stale source frames instead of queuing them.
- Native text and stored animation are separate paths. Native text uses E2 04 and E2 05 and does not upload stored media. Use explicit `--flash` for stored animation replacement. See historical notes for observations and limitations.

On the one tested curtain, 20–25 sustained writes/sec rendered full checkerboard frames reliably; 30 lagged, 35+ froze the pattern despite successful host-side writes. Sparse workloads behaved differently. Fill/clear recovered normally. The native game defaults to 20 writes/sec and never exceeds 25. Painting disappeared on power cycling, restoring the old animation, but this does not prove zero internal flash writes.

No personal MAC, HCI capture, firmware dump, or device identifier is included in this repository.
