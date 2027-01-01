#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The watermark on drawn pictures: it has to be readable where it belongs and leave the rest alone. Needs no camera."""
from datetime import datetime
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'photos'))
import mark

when = datetime(2026, 12, 31, 9, 5)
lines = mark.words(mark.NAME, f'{mark.DATES[0]} {mark.TIMES[0]}', when)
assert lines[0] == 'Galaxy A52' and lines[1].startswith('31 ') and lines[1].endswith(' 2026 09:05') and not mark.words(None, '', when)
assert [mark.words(None, form, when)[0] for form in (*mark.DATES[1:], *mark.TIMES)] == [f'31 {when:%b} 2026', '2026.12.31', '09:05', f'9:05 {when:%p}']
w, h = 640, 480
with tempfile.TemporaryDirectory() as folder:
    file = Path(folder) / 'still.bin'
    for orientation, turn in ((1, lambda x, y: (x, y)), (3, lambda x, y: (w - 1 - x, h - 1 - y)),
                              (6, lambda x, y: (h - 1 - y, x)), (8, lambda x, y: (y, w - 1 - x))):
        for side in 0, .5, 1:
            for zoom, to, high, serif in (1, None, False, False), (2, (640, 360), False, True), (1, None, True, False), (1, (640, 288), True, True):
                file.write_bytes(bytes([100]) * (w * h) + bytes([200, 60]) * (w * h // 4))
                mark.apply(file, w, h, orientation, lines, side, high, serif, zoom, to)
                data = file.read_bytes()
                assert len(data) == w * h * 3 // 2
                part = (w / zoom, w / zoom * to[1] / to[0]) if to else (w, h)
                up = part[::-1] if orientation in (6, 8) else part
                away = turn((w - part[0]) / 2, (h - part[1]) / 2)
                spots = [turn(i % w, i // w) for i in range(w * h) if data[i] > (180 if min(part) > 360 else 130)]        # letters of 5 pixels are pale
                left, top = min(turn(0, 0)[0], turn(w - 1, h - 1)[0]), 0
                # inside the part that is kept, in upright pixels
                x0, y0 = ((h if orientation in (6, 8) else w) - up[0]) / 2, ((w if orientation in (6, 8) else h) - up[1]) / 2
                xs, ys = [x - x0 for x, _ in spots], [y - y0 for _, y in spots]
                unit = min(part) / 360
                assert 40 * unit * unit < len(spots) < up[0] * up[1] / 20, (orientation, side, zoom, len(spots))
                assert min(xs) > 19 * unit and max(xs) < up[0] - 19 * unit
                above = 32 if up[1] > 2 * up[0] else 20       # an upright photo of the shape Full
                low, high = ((above - 1) * unit, (above + 31) * unit) if high else (up[1] - 51 * unit, up[1] - 19 * unit)
                assert low < min(ys) and max(ys) < high, (orientation, side, zoom, min(ys), max(ys))
                middle = (min(xs) + max(xs)) / 2 / up[0]
                assert (middle < .5 if side == 0 else middle > .5 if side == 1 else abs(middle - .5) < .02), (orientation, side, middle)
                # the longer line is flush with its edge, both lines are there and stand upright: the first is the shorter one
                first, second = ([x for x, y in zip(xs, ys) if (y > low + 16 * unit) == second] for second in (False, True))
                assert first and second and max(first) - min(first) < max(second) - min(second)
                colours = data[w * h:]
                assert {colours[0], colours[1]} == {200, 60} and 20 * unit * unit < sum(abs(c - 128) < 45 for c in colours) < w * h / 20
                assert sum(v != 100 for v in data[:w * h]) < w * h / 8
    file.write_bytes(bytes([100]) * (w * h * 3 // 8))       # little light: a picture of half the size
    mark.apply(file, w, h, 6, lines)
    assert file.read_bytes() != bytes([100]) * (w * h * 3 // 8)
# What the menu shows: the letters stand in the corner that was chosen
for side, high in (0, False), (1, True), (0, True), (1, False):
    w, h, pixels = mark.sample(lines, side, high, False)
    spots = [divmod(i, w)[::-1] for i, v in enumerate(pixels) if v > 180]
    assert len(pixels) == w * h and spots and (max if side == 0 else min)(x for x, _ in spots) * 2 // w == side
    top, bottom = min(y for _, y in spots), max(y for _, y in spots)
    # two lines of 15 units of 2 pixels each, with 20 units to the edge of the photo
    assert abs((top if high else h - bottom) - 40) < 14 and bottom - top < 60, (high, top, bottom)
print('ok')
