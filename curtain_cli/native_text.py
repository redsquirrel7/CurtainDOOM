"""Experimental native scrolling text for the owned C2 V6 16x16 curtain.

Derived from local Surplife captures. Hue/saturation conversion is provisional.
No EA animation-storage upload is performed.
"""
from dataclasses import dataclass
import colorsys

@dataclass(frozen=True)
class TextCommand:
    payload: bytes
    cmd_id: int = 0x0A

# Exact captured 6-column glyphs; each column is a big-endian 16-bit mask.
CAPTURED = {k: bytes.fromhex(v) for k,v in {
    'A':'03c01d0061001d0003c00000',
    'B':'7fc04440444044403b800000',
    'C':'3f8040404040404001800000',
    'H':'7fc00400040004007fc00000',
    'E':'7fc044404440444040400000',
    'L':'7fc000400040004000400000',
    'O':'3f804040404040403f800000',
    'W':'7c0003c07c0003c07c000000',
    'R':'7fc044004400460039c00000',
    'D':'7fc04040404020801f000000',
    'F':'7fc044004400440040000000',
    'G':'3f8040404040428033c00000',
    'I':'000040407fc0404000000000',
    'J':'0180004000407f8000000000',
    'K':'7fc004001b0060c000000000',
    ' ':'000000000000000000000000',
}.items()}
# Original simple 5x7 fallback, centered in the same vertical band.
FONT = {
 'F':'11111/10000/10000/11110/10000/10000/10000',
 'G':'01110/10001/10000/10111/10001/10001/01110',
 'I':'11111/00100/00100/00100/00100/00100/11111',
 'J':'00111/00010/00010/00010/10010/10010/01100',
 'K':'10001/10010/10100/11000/10100/10010/10001',
 'M':'10001/11011/10101/10101/10001/10001/10001',
 'N':'10001/11001/10101/10011/10001/10001/10001',
 'P':'11110/10001/10001/11110/10000/10000/10000',
 'Q':'01110/10001/10001/10001/10101/10010/01101',
 'S':'01111/10000/10000/01110/00001/00001/11110',
 'T':'11111/00100/00100/00100/00100/00100/00100',
 'U':'10001/10001/10001/10001/10001/10001/01110',
 'V':'10001/10001/10001/10001/10001/01010/00100',
 'X':'10001/10001/01010/00100/01010/10001/10001',
 'Y':'10001/10001/01010/00100/00100/00100/00100',
 'Z':'11111/00001/00010/00100/01000/10000/11111',
 '0':'01110/10001/10011/10101/11001/10001/01110',
 '1':'00100/01100/00100/00100/00100/00100/01110',
 '2':'01110/10001/00001/00010/00100/01000/11111',
 '3':'11110/00001/00001/01110/00001/00001/11110',
 '4':'00010/00110/01010/10010/11111/00010/00010',
 '5':'11111/10000/10000/11110/00001/00001/11110',
 '6':'01110/10000/10000/11110/10001/10001/01110',
 '7':'11111/00001/00010/00100/01000/01000/01000',
 '8':'01110/10001/10001/01110/10001/10001/01110',
 '9':'01110/10001/10001/01111/00001/00001/01110',
 '!':'00100/00100/00100/00100/00100/00000/00100',
 '?':'01110/10001/00001/00010/00100/00000/00100',
 '.':'00000/00000/00000/00000/00000/00100/00100',
 '-':'00000/00000/00000/11111/00000/00000/00000',
 ':':'00000/00100/00100/00000/00100/00100/00000',
}
COLORS = {(255,0,0): bytes.fromhex('0064'), (0,255,0): bytes.fromhex('3be4')}
ANIMATIONS = {"fixed": 0, "twinkle": 1, "left": 2, "right": 3, "up": 4, "down": 5}

def color_word(color):
    """Experimental 9-bit hue (degrees), 7-bit saturation (percent).

    RGB value is not represented independently; use playback brightness.
    Preserve the two hardware-verified presets exactly.
    """
    if len(color) != 3 or any(not isinstance(c, int) or not 0 <= c <= 255 for c in color):
        raise ValueError('Expected three RGB channels in 0..255')
    if color == (0, 0, 0):
        raise ValueError('Black text is not supported by native encoding; use --flash or off')
    if color in COLORS:
        return COLORS[color]
    h, sat, _ = colorsys.rgb_to_hsv(*(c / 255 for c in color))
    return ((round(h * 360) % 360) << 7 | round(sat * 100)).to_bytes(2, 'big')
MAX_CHARS = 30  # conservative single-MTU bound, longest captured message has 11 glyphs

def glyph(char):
    if char in CAPTURED:
        return CAPTURED[char]
    if char not in FONT:
        raise ValueError(f'Unsupported native character {char!r}; use A-Z, digits, spaces or !?.-:')
    rows = FONT[char].split('/')
    # 7 rows at y=2..8, using the same MSB-top convention as captured glyphs.
    return b''.join(sum((row[x]=='1') << (13-y) for y,row in enumerate(rows)).to_bytes(2,'big') for x in range(5)) + b'\x00\x00'

def bitmap(message, color, *, colors=None):
    if not message.isascii() or not message.strip() or len(message)>MAX_CHARS:
        raise ValueError(f'Native text requires 1–{MAX_CHARS} ASCII characters')
    words = [color_word(color)] * len(message) if colors is None else [color_word(c) for c in colors]
    if len(words) != len(message):
        raise ValueError("One color per character required")
    return TextCommand(bytes.fromhex('e2040000') + b''.join(b'\x0c'+glyph(ch)+word for ch,word in zip(message.upper(),words)))

def gradient_colors(message, start, end):
    # Interpolate HSV hue over shortest arc, and saturation. Intensity remains global.
    color_word(start); color_word(end)
    h1,s1,_ = colorsys.rgb_to_hsv(*(c/255 for c in start))
    h2,s2,_ = colorsys.rgb_to_hsv(*(c/255 for c in end))
    if s1 == 0: h1 = h2
    if s2 == 0: h2 = h1
    delta = (h2-h1+0.5)%1-0.5
    out = []
    for i in range(len(message)):
        t = i / max(1,len(message)-1)
        out.append(tuple(round(c*255) for c in colorsys.hsv_to_rgb((h1+t*delta)%1,s1+t*(s2-s1),1)))
    return out

def rainbow_colors(message):
    return [tuple(round(c*255) for c in colorsys.hsv_to_rgb(i/max(1,len(message)),1,1)) for i in range(len(message))]

def playback(speed, brightness, animation="left", *, mode_only=False, background=None, preset=None):
    if not (0 <= speed <= 100 and 1 <= brightness <= 100):
        raise ValueError('Native text speed or brightness out of range')
    data = bytearray.fromhex('e205ff0000000000000000001e325002')
    if animation not in ANIMATIONS:
        raise ValueError("Unknown native text animation")
    data[2] = 0x02 if mode_only else 0xff
    if background is not None and background != (0,0,0):
        data[8] = 2
        data[10:12] = color_word(background)
    if preset is not None:
        if not isinstance(preset,int) or not 1 <= preset <= 7:
            raise ValueError("Gradient preset must be 1–7")
        # Reproduce the captured preset control fields; meaning of 0x6464 is unverified.
        data[3:8] = bytes((1,preset,0,0x64,0x64))
    data[15] = ANIMATIONS[animation]
    data[13] = speed
    data[14] = brightness
    return TextCommand(bytes(data))
