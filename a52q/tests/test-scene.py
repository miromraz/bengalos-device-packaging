#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The scene optimizer and the dish search of A52 Photo with stand-ins for Samsung's programs. Needs no camera."""
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / folder) for folder in ('photos', 'recording')]
import beauty
import scene

# The scene is the first pixel, if the question is right.
PROGRAM = '''
import struct, sys
into, out = sys.stdin.buffer, sys.stdout.buffer
while head := into.read(12):
    w, h, angle = struct.unpack('<3i', head)
    data = into.read(w * h * 3 // 2)
    if data[0] == 99: break
    out.write(struct.pack('<5i', data[0] * (angle == 90), 1, 2, 3, 4)); out.flush()
'''
# The box is the first four pixels, times ten.
FOOD = '''
import struct, sys
into, out = sys.stdin.buffer, sys.stdout.buffer
while head := into.read(16):
    w, h, x, y = struct.unpack('<4i', head)
    data = into.read(w * h * 3 // 2)
    if (x, y) != (16, 36): break
    out.write(struct.pack('<4i', *(v * 10 for v in data[:4]))); out.flush()
'''
# A palm when the first pixel is the angle divided by ten.
HAND = PROGRAM.replace('data[0] * (angle == 90)', 'data[0] == angle // 10')
beauty.sandbox = lambda root, program, *numbers: [sys.executable, '-c', {'/h/food': FOOD, '/h/hand': HAND}.get(program, PROGRAM)]
PLANES = 0, 64, 64 * 48, 64


def test_detector():
    scene.AGAIN = scene.CALM = 0
    scene.STEP = 7
    looks = scene.Detector()
    asked = []
    ask = looks.box.ask
    looks.box.ask = lambda *parts: (asked.append(1), ask(*parts))[1]

    def show(level, times=2):
        for _ in range(times):
            looks.look(bytes([level]) * (64 * 72) + bytes(500), 64, 48, PLANES)     # the camera's end with the memory page
            limit = time.monotonic() + 10
            while looks.busy and time.monotonic() < limit:
                time.sleep(.01)
        return looks.scene

    assert show(26) == 0 and not asked, 'looks without being asked'
    looks.want(True)
    assert show(26, 1) == 0 or not asked, 'looks while the picture moves'
    assert show(26) == 26 and len(asked) == 1
    assert show(28, 5) == 26 and len(asked) == 1, 'the same picture again'
    assert show(2) == 2 and len(asked) == 2
    looks.want(False)
    assert looks.scene == 0
    looks.want(True)
    assert show(2) == 2 and len(asked) == 3, 'looks again after a break'
    assert show(99) == 0 and looks.off, 'goes on without a program'
    looks.box.close()


def test_palm():
    seen = []
    looks = scene.Palm(lambda: seen.append(1))

    def show(level):
        looks.next = 0
        looks.look(bytes([level]) * (64 * 72) + bytes(500), 64, 48, PLANES)
        limit = time.monotonic() + 10
        while looks.busy and time.monotonic() < limit:
            time.sleep(.01)
        return len(seen)

    assert show(27) == 0, 'looks without being asked'
    looks.wanted = True
    assert show(26) == 0 and show(27) == 1
    looks.turn = 90             # the phone lies on its side
    assert show(27) == 1 and show(18) == 2
    looks.next = time.monotonic() + 100
    looks.look(bytes(64 * 72), 64, 48, PLANES)
    assert not looks.busy, 'every picture is too much'
    assert show(99) == 2 and looks.off, 'only the button is left after a fault'
    looks.box.close()


def test_dish():
    # Samsung's rules for a picture of 1440 x 1080
    for box, middle, size in (((420, 240, 1020, 840), (.5, .5), 600 / 1440), ((162, 279, 621, 702), (391 / 1440, 490 / 1080), 423 / 1440),
                              ((0, 0, 0, 0), (.25, .75), .32), ((100, 100, 700, 300), (400 / 1440, 200 / 1080), .32),
                              ((-100, 0, 1400, 1080), (650 / 1440, .5), .48), ((1300, 900, 1700, 1300), (1, 1), 400 / 1440)):
        got = scene.circle(box, (.25, .75), 1440, 1080)
        assert all(abs(a - b) < 1e-6 for a, b in zip((*got[0], got[1]), (*middle, size))), (box, got)
    scene.FOCUS, scene.LATE, scene.CALM, scene.STEP = .05, .4, 0, 7
    found = []
    dish = scene.Dish(lambda *answer: found.append(answer))

    def show(*levels):
        for level in levels:
            dish.look(bytes((1, 1, 4, 3)) + bytes([level]) * (64 * 72), 64, 48, PLANES)
            while dish.busy:
                time.sleep(.01)

    show(1, 1)
    assert not found and not dish.box.process, 'looks without a touch'
    dish.find((.25, .75))
    show(1, 1)
    assert not found, 'looks before the camera has focused'
    time.sleep(.06)
    show(1, 100)
    assert not found, 'looks while the picture moves'
    show(100, 100)
    assert found == [((.25, .75), (25 / 64, 20 / 48), 20 / 64)], found
    dish.find((.25, .75))
    time.sleep(.45)
    show(1, 100, 1, 1)
    assert len(found) == 1 and not dish.spot, 'gives up when the picture never gets calm'
    dish.find((.9, .9))
    time.sleep(.06)
    show(1, 1)
    assert len(found) == 1 and dish.off, 'goes on without a program'
    dish.box.close()


def test_tone():
    calls, later = [], []

    class Then:
        iso = 0

        def apply_nv12(self, path, width, height):
            later.append(self.iso)

    beauty.change = lambda root, program, fds, *numbers: calls.append((program, *numbers))
    with tempfile.NamedTemporaryFile() as photo:
        def take(number, **shot):
            tone = scene.Tone(number, Then())
            tone.iso, tone.shot = 640, dict(dict(camera='main', exposure=40000, gain=29.49, flash=False), **shot)
            tone.apply_nv12(photo.name, 4624, 3468)
            got = calls[:]
            calls.clear()
            return got

        # Samsung's own exposure value for 1/25 s at gain 29.49 was 3.477, and 6.696 for the Ultra-wide's 1/50 s at 4.51
        (program, w, h, camera, zoom, number, gain, drc, bright), = take(0, kind='0x063', lux=344.3, drc=1.5, zoom=2)
        assert (program, w, h, camera, zoom, number, gain, drc) == ('/h/tone', 4624, 3468, 0, 2, 0, 29.49, 1.5) and abs(bright - 3.477) < .01, bright
        (*_, camera, _, _, _, _, bright), = take(0, kind='0x0a2', camera='wide', exposure=20000, gain=4.512)
        assert camera == 50 and abs(bright - 6.696) < .01, bright
        assert take(26, kind='0x053')[0][5] == 26 and take(26, kind='single')
        # bright HDR and the dark have scenes of their own, the dark whatever is in view
        assert [take(n, kind='0x063', lux=lux)[0][5] for n, lux in ((0, 229), (26, 229), (0, 470), (26, 470))] == [10000, 26, 10003, 10003]
        assert not take(26, kind='0x055', lux=470) and take(26, kind='0x055', lux=470, camera='macro')
        assert not (take(0, kind='0x053') or take(0, kind='single') or take(0) or take(26, kind='single', flash=True) or take(26, kind='0x002'))
        assert later == [640] * len(later) and len(later) == 15
        beauty.change = lambda *_: subprocess.run(['false'], check=True)
        take(26, kind='0x053')
        assert len(later) == 16, 'the photo goes on without it'


test_detector()
test_palm()
test_dish()
test_tone()
print('ok')
