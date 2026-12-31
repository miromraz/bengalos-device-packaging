#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The scene optimizer of A52 Photo with stand-ins for Samsung's programs. Needs no camera."""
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
beauty.sandbox = lambda root, program, *numbers: [sys.executable, '-c', PROGRAM]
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
test_tone()
print('ok')
