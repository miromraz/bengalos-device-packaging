#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The scanner of A52 Photo with a stand-in for Samsung's program. Needs GTK, no camera."""
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / folder) for folder in ('photos', 'recording')]
import beauty
import scan
from gi.repository import GdkPixbuf, GLib

# Finds a page if the first pixel is bright and its colour comes in the right order. Cuts out the box around the corners.
PROGRAM = '''
import struct, sys
into, out = sys.stdin.buffer, sys.stdout.buffer
while head := into.read(44):
    what, w, h, *c = struct.unpack('<3i8f', head)
    data = into.read(w * h * 3 // (1 if what else 2))
    if what < 2:
        out.write(struct.pack('<i8f', data[0] > 99 and (what > 0 or data[w * h:w * h + 2] == bytes([200, 50])), .2, .1, .8, .1, .8, .7, .2, .7))
    else:
        l, t, r, b = round(c[0] * w), round(c[1] * h), round(c[4] * w), round(c[5] * h)
        out.write(struct.pack('<2i', r - l, b - t) + b''.join(data[(y * w + l) * 3:(y * w + r) * 3] for y in range(t, b)))
    out.flush()
'''
READER = '''
import struct, sys
w, h = struct.unpack('<2i', sys.stdin.buffer.read(8))
assert len(sys.stdin.buffer.read()) == w * h * 3
assert sys.argv[1:] == ['places']
sys.stdout.buffer.write('10,20,60,40,One,\\t70,20,120,40,zwei\\n10,50,90,70,Straße\\n\\n10,100,60,120,End\\n'.encode())
'''
# As the real box: it may not end with the thread that asked first.
beauty.sandbox = lambda root, program, *more: [*(['bwrap', '--die-with-parent', '--dev-bind', '/', '/'] if shutil.which('bwrap') else []),
                                        sys.executable, '-c', READER if program == '/h/ocr' else PROGRAM, *more]


def near(one, other):
    return all(abs(a - b) < 1e-5 for p, q in zip(one, other, strict=True) for a, b in zip(p, q, strict=True))


def test_viewfinder():
    seen, there = [], threading.Event()
    reader = scan.Reader(lambda corners: (seen.append(corners), there.set()))
    view = bytes([120]) * (64 * 48) + bytes([50, 200]) * (64 * 12) + bytes(500)     # the camera's end with the memory page
    reader.look(view, 64, 48, (0, 64, 64 * 48, 64))
    assert not reader.busy, 'looks without being asked'
    reader.wanted = True
    for picture in view, view, bytes(len(view)):
        there.clear()
        reader.next = 0
        reader.look(picture, 64, 48, (0, 64, 64 * 48, 64))
        assert there.wait(10)
        time.sleep(.3)
    # x .2 to .8 and y .1 to .7 of the lying picture: x .3 to .9 and y .2 to .8 of the upright one
    assert near(seen[0], [(.3, .2), (.9, .2), (.9, .8), (.3, .8)]) and seen[1] == seen[0] and seen[2] is None, seen
    reader.scanner.close()


def test_steady():
    clock, real = [0.], scan.time.monotonic
    scan.time.monotonic = lambda: clock[0]
    try:
        steady, page = scan.Steady(), [(.2, .2), (.8, .2), (.8, .8), (.2, .8)]

        def after(seconds, corners):
            clock[0] += seconds
            return steady(corners, 360, 480)
        assert after(0, page) is None and after(1.9, page) is False and after(.1, page) is True, 'not after two seconds'
        assert after(.1, page) is None, 'twice at once'
        assert after(1, [(x + .03, y) for x, y in page]) is False and after(.5, [(x + .06, y) for x, y in page]) is None, 'moved'
        assert after(1.9, [(x + .06, y) for x, y in page]) is False
        assert after(.1, None) is None and after(.1, page) is None, 'went on after the page was gone'
        for corners in [(x / 2 + .3, y / 2 + .3) for x, y in page], [(x + .45, y) for x, y in page]:     # small, not in the middle
            assert after(0, corners) is None and after(5, corners) is None, corners
        tall = [(.4, .1), (.6, .1), (.6, .7), (.4, .7)]
        assert after(0, tall) is None and after(2, tall) is True, 'one long side is enough'
    finally:
        scan.time.monotonic = real


def test_photo():
    with tempfile.TemporaryDirectory() as folder:
        photo, output = Path(folder) / '.A52-scan-1.jpg', Path(folder) / 'A52-scan-1.jpg'
        picture = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 400, 300)
        picture.fill(0xc0c0c0ff)
        jpeg = picture.save_to_bufferv('jpeg', [], [])[1]
        body = b'Exif\0\0II' + struct.pack('<HI', 42, 8) + struct.pack('<H', 1) + struct.pack('<HHIHH', 274, 3, 1, 6, 0) + bytes(4)
        photo.write_bytes(jpeg[:2] + b'\xff\xe1' + struct.pack('>H', len(body) + 2) + body + jpeg[2:])
        loop, results, read = GLib.MainLoop(), [], []
        editor = scan.Editor(scan.Scanner(), lambda path: (results.append(path), loop.quit()))
        GLib.timeout_add_seconds(20, loop.quit)

        def save():
            if not editor.sheet:
                return True
            assert editor.sheet.size == (300, 400), 'not upright'
            assert near(editor.sheet.corners, [(.2, .1), (.8, .1), (.8, .7), (.2, .7)]), editor.sheet.corners
            if not editor.keys[2].get_sensitive():
                return True         # reads
            if not read:
                read.append(editor.keys[2].get_label())
                editor.keys[2].emit('clicked')
                return True
            words, key = editor.words, editor.keys[2]
            faults, hook = [], sys.excepthook
            sys.excepthook = lambda *what: faults.append(what)        # GTK would only print them
            for picture in editor.sheet, words:
                picture.snapshot(scan.Gtk.Snapshot(), 60, 80)
            sys.excepthook = hook
            assert not faults, faults
            assert read == ['Extract text'] and editor.view.get_paintable() == words and words.size == (180, 240), 'no text'
            assert words.text() == 'One, zwei\nStraße\n\nEnd' and key.get_label() == 'Copy all'
            editor.place = lambda x, y: (x, y)          # the test has no window
            editor.grab(None, 90 / 180, 30 / 240)
            assert words.text() == 'zwei' and key.get_label() == 'Copy'
            editor.drag(None, -.3, .15)
            assert words.text() == 'zwei\nStraße'
            editor.grab(None, 90 / 180, 30 / 240)       # the first word moves on, the last one stays
            editor.drag(None, -.3, 0)
            assert words.text() == 'One, zwei\nStraße'
            pixel = words.at(.5, .5)
            words.zoom(2, pixel, .4, .5)
            assert near([words.at(.4, .5)], [pixel]) and words.near(.4, .5, .01) is None and words.text() == 'One, zwei\nStraße'
            words.zoom(99, (0, 0), .5, .5)
            assert words.scale == words.MOST and words.at(0, 0) == (0, 0)
            words.zoom(.5, pixel, .5, .5)
            assert words.scale == 1 and words.at(1, 1) == (180, 240)
            editor.grab(None, .9, .9)
            editor.drag(None, .01, 0)
            assert words.chosen is None and key.get_label() == 'Copy all', 'beside the text'
            del editor.place
            editor.cancel()
            assert editor.view.get_paintable() == editor.sheet and not editor.words and editor.get_visible(), 'not back at the page'
            editor.save()
            return False

        editor.open(photo, scan.WHOLE)
        GLib.timeout_add(20, save)
        loop.run()
        assert results == [output] and not photo.exists() and not editor.get_visible(), results
        page = GdkPixbuf.Pixbuf.new_from_file(str(output))
        assert (page.get_width(), page.get_height(), page.get_option('orientation')) == (180, 240, '1')
        editor.scanner.close()


page = [(.1, .2), (.9, .2), (.9, .7), (.1, .7)]
assert scan.turned(page, 0) == page and scan.turned(page, 90)[:2] == [(1 - .7, .1), (1 - .2, .1)]
scan.Gtk.init()
test_viewfinder()
test_steady()
test_photo()
print('ok')
