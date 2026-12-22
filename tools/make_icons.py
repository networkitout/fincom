"""Draw FinCom's home-screen icons from the same shapes as static/favicon.svg, with nothing outside the standard library.

Run it after changing favicon.svg: python3 tools/make_icons.py
Phones round the corners themselves, so these icons fill the whole square.
"""
import math
import struct
import zlib
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / 'static'
BACKGROUND = (0x68, 0x59, 0xe6)
LINE = (0xff, 0xff, 0xff)
DOT = (0xbd, 0xb4, 0xff)
# In favicon.svg's 40-unit box: three rounded lines and a dot.
LINES = [((11, 13), (29, 13)), ((11, 20), (24, 20)), ((11, 27), (19, 27))]
HALF_WIDTH = 1.4
DOT_CENTER, DOT_RADIUS = (28.8, 27), 2.1
SAMPLES = 4


def color_at(x, y):
    for (x1, y1), (x2, y2) in LINES:
        nearest = min(max(x, x1), x2)
        if math.hypot(x - nearest, y - y1) <= HALF_WIDTH:
            return LINE
    if math.hypot(x - DOT_CENTER[0], y - DOT_CENTER[1]) <= DOT_RADIUS:
        return DOT
    return BACKGROUND


def draw(size):
    rows = []
    scale = 40 / size
    for row in range(size):
        line = bytearray([0])
        for column in range(size):
            total = [0, 0, 0]
            for i in range(SAMPLES):
                for j in range(SAMPLES):
                    color = color_at((column + (i + 0.5) / SAMPLES) * scale, (row + (j + 0.5) / SAMPLES) * scale)
                    total = [a + b for a, b in zip(total, color)]
            line.extend(round(value / SAMPLES ** 2) for value in total)
        rows.append(bytes(line))
    return rows


def png(size):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    header = struct.pack('>IIBBBBB', size, size, 8, 2, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header)
            + chunk(b'IDAT', zlib.compress(b''.join(draw(size)), 9)) + chunk(b'IEND', b''))


if __name__ == '__main__':
    for name, size in (('apple-touch-icon.png', 180), ('icon-192.png', 192), ('icon-512.png', 512)):
        (STATIC / name).write_bytes(png(size))
        print(f'Wrote static/{name}')
