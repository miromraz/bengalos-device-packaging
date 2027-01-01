#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Panorama with the stock engine: the way of the pictures and the app's rules, with a stand-in for the engine."""
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'photos')]
import beauty
import panorama

FAKE = '''
import mmap, os, struct, sys
file, w, h, turn, across, down = map(float, sys.argv[1:])
w, h, size = int(w), int(h), int(w * h) * 3 // 2
room, n = mmap.mmap(int(file), 2 * size), 0
while ask := os.read(0, 1):
    if ask == b'\\0':
        photo = open(sys.argv[0] + '.jpg', 'rb').read()
        os.write(1, struct.pack('=4i', len(photo), 64, 48, int(turn)) + photo)
        break
    n += 1
    assert room[0] == n and room[w * h - 1] == n and room[w * h] == 100 + n and room[size - 1] == 100 + n, n
    room[size:size + 256 * 24 * n * 3 // 2] = bytes(256 * 24 * n * 3 // 2)
    os.write(1, struct.pack('=8i', 0x8080 if n == 3 else 0, 4 if n > 1 else 0, -24, 36, 1, n, 256 * (n > 1), 24 * n))
'''


class Camera:
    def hold(self):
        return 10_000, 4.0


class Picture:
    """4K with the rows below that the encoder needs"""
    W, H = panorama.Stitcher.SIZE
    places = W, 2176, 0, W, W * 2176, W

    def __init__(self, number):
        self.fd = os.memfd_create('picture')
        os.write(self.fd, bytes([number]) * (self.W * self.H) + bytes(self.W * 16) + bytes([100 + number]) * (self.W * self.H // 2) + bytes(self.W * 8))

    def __del__(self):
        os.close(self.fd)


def ready(stitcher):
    end = time.monotonic() + 5
    while not stitcher.free.is_set() and not stitcher.over:
        assert time.monotonic() < end
        time.sleep(.002)


with tempfile.TemporaryDirectory() as tmp:
    fake = Path(tmp) / 'engine'
    fake.write_text(FAKE)
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=s=64x48', '-frames:v', '1', '-update', '1', f'{fake}.jpg'], check=True)
    beauty.sandbox = lambda root, program, *numbers: [sys.executable, str(fake), *map(str, numbers)]
    panorama.fcntl = SimpleNamespace(ioctl=lambda *_: 0)        # only for a camera's buffer

    s = panorama.Stitcher(Camera())
    s.start(0)
    assert s.hint == s.LOST and s.problem
    for number in range(1, 9):
        ready(s)
        s.free.clear()
        s.observe(Picture(99))      # the engine is not ready
        s.free.set()
        s.observe(Picture(number))
        ready(s)
        assert s.count == number and not s.over, s.problem
        assert (s.hint == 'Move slowly') == (number > 2)
    s.slow = 0
    assert s.way == panorama.RIGHT and s.problem is None and s.strip.get_height() == 192
    assert s.angle == 53 and s.hint == '53° of 330°', s.angle       # 192 of 144 rows for 39.4 degrees
    saved = s.save(Path(tmp) / 'out', (48.8584, 2.2945, None, 0))
    s.close()
    tags = subprocess.check_output(['ffprobe', '-v', 'error', '-show_frames', '-of', 'flat', saved], text=True)
    assert 'width=64' in tags and saved.read_bytes()[2:10] == b'\xff\xe1' + saved.read_bytes()[4:6] + b'Exif'
    assert struct.pack('<HHIHH', 274, 3, 1, 6, 0) in saved.read_bytes()[:400]       # the phone was upright

    # The guide on a screen of 360 x 640: each direction starts at its own end, the frame is at the other end of the strip.
    for way, first, last in ((panorama.RIGHT, 0, 1), (panorama.LEFT, 1, 0), (panorama.DOWN, 0, 1), (panorama.UP, 1, 0)):
        s.way, s.angle, s.at, axis = way, 165, (0, 0), 0 if way > 2 else 1
        box, strip, frame, off = s.places(360, 640)
        ends = [(r[axis], r[axis] + r[axis + 2]) for r in (box, strip, frame)]
        assert abs(ends[0][first] - ends[1][first]) < 3 and abs(ends[1][last] - ends[2][last]) < 3 and off == 0, (way, ends)
        assert abs(ends[1][last] - sum(ends[0]) / 2) < 3, 'half of the way'
        assert abs(box[3 - axis] - frame[3 - axis]) < .01, 'as wide as the box'
    s.way, s.at = panorama.RIGHT, (0, -2160)
    assert s.places(360, 640)[3] == .5
    s.at = 3840 * .3, 2160
    box, _, frame, off = s.places(360, 640)
    assert abs(off - .3) < .001 and frame[1] > box[1]       # too low

    wide = panorama.Stitcher(None, 'wide')
    wide.way, wide.angle = panorama.RIGHT, 320
    box, strip, frame, _ = wide.places(360, 640)
    assert abs(frame[2] - 340 * 72.8 / 320) < .01 and abs(strip[2] - box[2]) < 5     # as far as it goes

    def rules(*told, since=0):
        s = panorama.Stitcher(None)
        s.newest = time.monotonic() - since
        for answer in told:
            assert not s.over
            s.told(*answer)
        return s.over, s.problem

    first, more, lost = (0, 0, (0, 0), 1, 0), (0, 4, (0, 0), 1, 1), (0x7001, 4, (0, 0), 0, 0)
    assert rules(first, more) == (False, None)
    assert rules(first) == (False, s.LOST)
    assert rules(first, (0x7003, 0, (0, 0), 0, 0)) == (True, s.PLAIN)
    assert rules(first, more, (0x7011, 4, (0, 0), 0, 0)) == (True, None)
    assert rules(first, more, *[lost] * 76) == (True, None)
    assert rules(*[(0, 0, (0, 0), 0, 0)] * 101) == (True, s.LOST)
    assert rules(first, more, (0, 4, (0, 0), 1, 96)) == (True, None)
    assert rules((0, 4, (0, 0), 0, 0), since=21) == (True, s.LOST)

    # An engine that ends by itself
    beauty.sandbox = lambda *_: ['false']
    s = panorama.Stitcher(Camera())
    s.start(0)
    s.observe(Picture(1))
    s.worker.join(5)
    assert s.over and 'failed' in s.problem
    s.close()
print('ok')
