#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Filters made from pictures in A52 Photo. Without arguments: the steps of my_filter.py with a stand-in for the engine.
test-my-filter.py PICTURE: also the engine on the phone. Its table must turn neutral colours towards those of the picture.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

data = tempfile.TemporaryDirectory()
os.environ['XDG_DATA_HOME'] = data.name
import gi
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import GdkPixbuf, GLib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'photos'))
import filters
import my_filter

filters.FOLDER = Path('/nowhere')
run, given = subprocess.run, []


def picture(width, height, alpha=False):
    path = Path(data.name) / 'picture.png'
    pixels = bytes((200, 100, 50, 0) if alpha else (200, 100, 50)) * (width * height)
    kind = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes(pixels), GdkPixbuf.Colorspace.RGB, alpha, 8, width, height, width * (3 + alpha))
    kind.savev(str(path), 'png')
    return path


def engine(command, input, **_):
    given.append(input)
    return subprocess.CompletedProcess(command, 0, bytes(range(256)) * (512 * 512 * 3 // 256))


def refused(path, text):
    try:
        my_filter.make(path)
    except ValueError as error:
        assert text in str(error), error
        return
    raise AssertionError(f'{path} accepted')


subprocess.run = engine
assert filters.names() == [] and not filters.is_own(None) and not filters.is_own('Warm') and filters.is_own('Filter 1')
assert my_filter.make(picture(400, 300)) == 'Filter 1' and given.pop() == bytes((200, 100, 50)) * (256 * 256)
assert my_filter.make(picture(300, 797, True)) == 'Filter 2' and len(given.pop()) == 256 * 256 * 3
saved = GdkPixbuf.Pixbuf.new_from_file(str(filters.file('Filter 2')))
assert (saved.get_width(), saved.get_height(), saved.get_pixels()[:4]) == (512, 512, bytes(range(4)))
half = GdkPixbuf.Pixbuf.new_from_file(str(picture(400, 600)))
half.new_subpixbuf(0, 300, 400, 300).fill(0x0a141eff)
half.savev(data.name + '/half.png', 'png')
assert my_filter.make(data.name + '/half.png', [.1, .5, .9, 1]) == 'Filter 3' and given.pop() == bytes((10, 20, 30)) * (256 * 256)
filters.file('Filter 3').unlink()

# The frame: an edge, a corner, the whole from its middle, and never smaller than 300 pixels
if GLib.getenv('DISPLAY') or GLib.getenv('WAYLAND_DISPLAY'):
    done = []
    cut = my_filter.Cut(None, data.name + '/half.png', done.append)
    cut.shown = lambda: [(200, 10), (300, 0)]
    for (x, y), (right, below), part in (((208, 150), (-20, 50), (0, 0, .9, 1)), ((12, 3), (10, 30), (.05, .1, .9, 1)), ((105, 160), (-50, 99), (0, .1, .85, 1)),
                                         ((60, 298), (0, -300), (0, .1, .85, .6)), ((105, 100), (99, 99), (.15, .43, 1, .93))):
        cut.grab(x, y)
        cut.pull(right, below)
        assert all(abs(a - b) < 1e-9 for a, b in zip(cut.part, part)), (cut.part, part)
    cut.get_titlebar().get_first_child().get_first_child().get_last_child().get_first_child().emit('clicked')
    assert done == [cut.part]
for number in range(3, 12):
    my_filter.make(picture(300, 300))
assert filters.names() == [f'Filter {n}' for n in range(1, 12)]
old = filters.Filter('Filter 11').file
filters.file('Filter 11').unlink()
filters.file('Filter 1').unlink()
time.sleep(.02)
assert my_filter.make(picture(300, 300)) == 'Filter 11' and filters.Filter('Filter 11').file != old
refused(picture(299, 400), 'small')
refused(picture(300, 798), 'long')
(Path(data.name) / 'text.png').write_text('no picture')
refused(Path(data.name) / 'text.png', 'Not a picture')
subprocess.run = run
if len(sys.argv) > 1:
    began = time.monotonic()
    name = my_filter.make(sys.argv[1])
    took = time.monotonic() - began
    table = GdkPixbuf.Pixbuf.new_from_file(str(filters.file(name))).get_pixels()
    look = lambda r, g, b: tuple(table[((b // 8 * 64 + g) * 512 + b % 8 * 64 + r) * 3:][:3])
    greys = [look(v, v, v) for v in (0, 16, 32, 48, 63)]
    print(f'{name} in {took:.1f} s, five greys become {greys}')
    assert all(sum(a) < sum(b) for a, b in zip(greys, greys[1:])) and greys != [(v * 255 // 63,) * 3 for v in (0, 16, 32, 48, 63)]
print('PASS')
