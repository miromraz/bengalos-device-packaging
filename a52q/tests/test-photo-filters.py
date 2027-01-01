#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The colour filters against the same sums on the processor. With a display also the picture for the window."""
import importlib.util
import math
import random
import tempfile
from pathlib import Path

import gi
gi.require_version('Gdk', '4.0')
gi.require_version('Gtk', '4.0')
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk

spec = importlib.util.spec_from_file_location('filters', Path(__file__).resolve().parents[1] / 'photos/filters.py')
filters = importlib.util.module_from_spec(spec)
spec.loader.exec_module(filters)
W, H = 90, 48      # rows that are no multiple of four


def bend(r, g, b):
    return [round(255 * (r / 63) ** .7), round((g + b) * 2.02), round(255 - b * 4.04)]


table = bytearray(512 * 512 * 3)
for blue in range(64):
    for green in range(64):
        for red in range(64):
            at = ((blue // 8 * 64 + green) * 512 + blue % 8 * 64 + red) * 3
            table[at:at + 3] = bytes(bend(red, green, blue))


def filtered(y, u, v, level):
    clip = lambda x: min(1, max(0, x))
    u, v = u - 128 / 255, v - 128 / 255
    rgb = [clip(y + 1.402 * v), clip(y - .344136 * u - .714136 * v), clip(y + 1.772 * u)]
    x, z = (min(max(.5 / 512 + 63.5 / 512 * c, .001), .123) * 512 - .5 for c in rgb[:2])
    blue, out = min(max(rgb[2], .01), .99) * 63, [0, 0, 0]
    for tile, part in ((math.floor(blue), 1 - blue % 1), (math.ceil(blue), blue % 1)):
        for column, row, weight in ((0, 0, (1 - x % 1) * (1 - z % 1)), (1, 0, x % 1 * (1 - z % 1)),
                                    (0, 1, (1 - x % 1) * (z % 1)), (1, 1, x % 1 * (z % 1))):
            at = ((tile // 8 * 64 + int(z) + row) * 512 + tile % 8 * 64 + int(x) + column) * 3
            for c in range(3):
                out[c] += part * weight * table[at + c] / 255
    return [a + (b - a) * level / 10 for a, b in zip(rgb, out)]


def luma(rgb):
    return .299 * rgb[0] + .587 * rgb[1] + .114 * rgb[2]


random.seed(1)
# Even areas of colour, so that the way chroma is spread does not count
blocks = [[random.randbytes(3) for _ in range(W // 6)] for _ in range(H // 6)]
picture = bytearray(W * H * 3 // 2)
for y in range(H):
    for x in range(W):
        picture[y * W + x] = blocks[y // 6][x // 6][0]
for y in range(H // 2):
    for x in range(W // 2):
        picture[W * H + y * W + 2 * x:W * H + y * W + 2 * x + 2] = blocks[y // 3][x // 3][1:]

with tempfile.TemporaryDirectory() as folder:
    filters.FOLDER = Path(folder)
    assert filters.names() == []
    pixbuf = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(bytes(table)), GdkPixbuf.Colorspace.RGB, False, 8, 512, 512, 1536)
    pixbuf.savev(folder + '/vivid_cool.sel', 'png', [], [])
    assert filters.names() == ['Cool']
    # The small pictures for the list: two halves of the picture, without and with the filter
    w, h = 1440, 1080
    halves = (200, 110, 150), (60, 140, 120)
    lying = b''.join(bytes([half[0]]) * (w // 2) for half in halves) * h + b''.join(bytes(half[1:]) * (w // 4) for half in halves) * (h // 2)
    made = filters.Samples(None).make((None, 'Cool'), 10, lying, w, h, (0, w, w * h, w))
    across, down = filters.Samples.SIZE
    for name, level in ((None, 0), ('Cool', 10)):
        for half, x in zip(halves, (across // 4, across * 3 // 4)):
            at = (down // 2 * across + x) * 4
            want = [255 * v for v in filtered(*(v / 255 for v in half), level)]
            assert len(made[name]) == across * down * 4 and all(abs(a - b) <= 2 for a, b in zip(made[name][at:at + 3], want)), (name, x, made[name][at:at + 4], want)
    for level in (0, 4, 10):
        photo = Path(folder) / 'still.bin'
        photo.write_bytes(picture)
        filters.Filter('Cool', level).apply_nv12(photo, W, H)
        got, worst = photo.read_bytes(), 0
        for row, line in enumerate(blocks):
            for column, (y, u, v) in enumerate(line):
                rgb = filtered(y / 255, u / 255, v / 255, level)
                light = luma(rgb)
                want = light, (rgb[2] - light) / 1.772 + 128 / 255, (rgb[0] - light) / 1.402 + 128 / 255
                x, down = column * 6 + 2, row * 6 + 2
                at = W * H + down // 2 * W + x
                worst = max(worst, *(abs(a - min(255, max(0, b * 255)))
                                     for a, b in zip((got[down * W + x], got[at], got[at + 1]), want)))
        print(f'strength {level}: at most {worst:.2f} of 255 off')
        assert worst <= 1.5
    try:
        filters.Filter('Cool').apply_nv12(photo, W, H + 2)
        raise SystemExit('a wrong size was taken')
    except ValueError:
        pass
    filters.Filter('Cool').apply_nv12(photo, 2 * W, 2 * H)      # a full size photo in little light
    # Food: fine stripes stay in the circle and blur away from it, grey gets warmer or colder there and white does not.
    w, h = 1920, 1440
    grey = Path(folder) / 'grey.bin'
    stripes = (b'\x60' * 6 + b'\xa0' * 6) * (w // 12)
    for warmth, blur in ((4, True), (8, False), (0, False)):
        grey.write_bytes(stripes * h + b'\x80' * (w * h // 2))
        filters.Food((.25, .5), .4, warmth, blur).apply_nv12(grey, w, h)
        out = grey.read_bytes()
        middle, side = (out[h // 2 * w + x:h // 2 * w + x + 12] for x in (480, 1800))
        tint = [out[w * h + h // 4 * w + w // 2 + c] for c in (0, 1)]
        print(f'food {warmth} {blur}: stripes {max(middle) - min(middle)} and {max(side) - min(side)}, colour {tint}')
        assert abs(max(middle) - min(middle) - 0x40) < 5 and (max(side) - min(side) < 0x30) == blur
        assert all(abs(c - 128) < 3 if warmth == 4 else (c - 128) * way * (warmth - 4) > 15 for c, way in zip(tint, (-1, 1)))
    grey.write_bytes(b'\xff' * (w * h) + b'\x80' * (w * h // 2))
    filters.Food(warmth=8).apply_nv12(grey, w, h)
    assert set(grey.read_bytes()[::997]) <= {254, 255, 127, 128, 129}
    # Focus by hand: edges are green, whatever colour they had
    light = [[random.randrange(80, 200) for _ in range(W // 3)] for _ in range(H // 3)]
    light = [[light[y // 3][x // 3] for x in range(W)] for y in range(H)]
    colours = bytes([140]) * (W * H // 2)

    def edge(x, y, limit):
        a, b, c = (light[y + n][x - 1:x + 2] for n in (-1, 0, 1))
        return abs(a[2] + b[2] + c[2] - a[0] - b[0] - c[0]) + abs(sum(c) - sum(a)) > limit

    for zoom, limit in ((1, 200), (3.55, 174)):
        photo.write_bytes(b''.join(map(bytes, light)) + colours)
        filters.Peaking(zoom).apply_nv12(photo, W, H)
        out, marked = photo.read_bytes()[W * H:], 0
        for y in range(H // 2):
            for x in range(W // 2):
                sharp = 1 <= x and 1 <= y < H // 2 - 1 and 2 * x < W - 9 and any(
                    edge(2 * x + a, 2 * y + b, limit) for a in (-1, 0) for b in (0, 1))
                marked += sharp
                assert all(abs(c - (88 if sharp else colours[0])) <= 1 for c in out[y * W + 2 * x:][:2]), (x, y, sharp)
        print(f'edges at {zoom} times: {marked} of {W * H // 4}')
    if Gtk.init_check():
        shown = [filters.Filter('Cool').show(bytes(picture), W, H, (0, W, W * H, W)) for _ in range(3)]
        load = Gdk.TextureDownloader.new(shown[1])
        load.set_format(Gdk.MemoryFormat.R8G8B8A8)
        data, row = load.download_bytes()
        data = data.get_data()
        y, u, v = blocks[2][3]
        want = filtered(y / 255, u / 255, v / 255, 10)
        got = data[14 * row + 20 * 4:14 * row + 20 * 4 + 3]
        print('window:', [round(c * 255) for c in want], list(got))
        assert all(abs(a - 255 * min(1, max(0, b))) <= 2 for a, b in zip(got, want))
        del shown, load
        assert [len(own.free) for own in filters.idle] == [3]
print('PASS')
