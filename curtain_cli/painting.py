"""Experimental local painting for the 16x16 C2 V6. No animation upload.

Painting has been hardware-tested. Power cycling restores stored animation;
internal flash behavior is still unknown. Keep streaming tests bounded.
"""
from dataclasses import dataclass
import colorsys

GRID = 16
ALL = tuple((x,y) for x in range(GRID) for y in range(GRID))

@dataclass(frozen=True)
class PaintCommand:
    payload: bytes
    cmd_id: int = 0x0A


def color_bytes(color, brightness=100):
    if len(color) != 3 or any(type(c) is not int or not 0 <= c <= 255 for c in color):
        raise ValueError('Expected three RGB channels in 0..255')
    if type(brightness) is not int or not 1 <= brightness <= 100:
        raise ValueError('Brightness must be 1..100')
    h,s,v = colorsys.rgb_to_hsv(*(c/255 for c in color))
    word = (round(h*360)%360)<<7 | round(s*100)
    return word.to_bytes(2,'big') + bytes([round(v*brightness)])


def mask(points):
    columns = [0]*GRID
    for x,y in points:
        if type(x) is not int or type(y) is not int or not (0 <= x < GRID and 0 <= y < GRID):
            raise ValueError('Coordinates must be integers from 0 to 15')
        columns[x] |= 1 << (15-y)
    return b''.join(c.to_bytes(2,'big') for c in columns)


def paint(points, color, brightness=100):
    m = mask(points)
    if not any(m):
        raise ValueError('Pixel selection is empty')
    return PaintCommand(b'\xe2\x06' + color_bytes(color, brightness) + m)


def reset():
    # Observed before six paint re-entry events in the phone capture.
    return PaintCommand(bytes.fromhex("e0 0e 01"))

def phone_frame(command, sequence):
    """Single-part V6 painting command, using the observed phone envelope."""
    if type(sequence) is not int or not 0 <= sequence <= 255:
        raise ValueError("Invalid sequence")
    payload = command.payload
    if payload != bytes.fromhex("e00e01") and not (len(payload)==37 and payload[:2]==bytes.fromhex("e206")):
        raise ValueError("Not a supported painting command")
    n = len(payload)
    return bytes([1, sequence, 0x80, 0]) + n.to_bytes(2,"big") + (n+1).to_bytes(2,"big") + bytes([0x0a]) + payload

def enter_frames(sequence):
    """Two application writes; BlueZ handles ACL fragmentation."""
    tail = enter_frame(sequence)
    head = bytes([0x41, sequence, 0, 0, 2, 2, 1, 0xf4, 0x0a, 0xe2, 0x0e]) + bytes(497)
    return [head, tail]

def enter_frame(sequence):
    # Special 0x41 transport envelope observed in seven painting resets.
    if type(sequence) is not int or not 0 <= sequence <= 255:
        raise ValueError('Unexpected transport sequence; cannot enter paint mode')
    return bytes([0x41, sequence, 0x80, 0x01, 0x00, 0x0f]) + bytes(15)


def line(x0,y0,x1,y1):
    mask([(x0,y0),(x1,y1)]) # validate before iterating
    dx,dy = abs(x1-x0), -abs(y1-y0)
    sx,sy = (1 if x0<x1 else -1), (1 if y0<y1 else -1)
    err=dx+dy
    out=[]
    while True:
        out.append((x0,y0))
        if (x0,y0)==(x1,y1): return out
        e2=2*err
        if e2>=dy: err+=dy; x0+=sx
        if e2<=dx: err+=dx; y0+=sy
