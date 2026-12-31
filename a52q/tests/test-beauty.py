#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Beauty of A52 Photo and A52 Video. Without arguments: the way of a picture through beauty.py, with a stand-in for the engine.
test-beauty.py PICTURE: also the engine on the phone, with any upright picture of one face.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

import gi
gi.require_version('Gdk', '4.0')
gi.require_version('Gtk', '4.0')
from gi.repository import Gtk

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'photos'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'recording'))
import beauty

seen = []


class Box:
    """In place of beauty.Live: every byte plus one"""

    def __init__(self, *numbers):
        seen.append(numbers)

    def __call__(self, levels, pixels):
        seen.append((list(levels), len(pixels)))
        return bytes((v + 1) % 256 for v in pixels)

    def close(self):
        seen.append('closed')


class Next:
    """In place of a filter"""

    def show(self, *args):
        seen.append(args)
        return 'shown'

    def apply_nv12(self, *args):
        seen.append(args)


W, H = 8, 4
b = beauty.Beauty()
b.levels, b.then = [2, 0, 1, 0], Next()
padded = b''.join(bytes([n * 8 + x for x in range(W)]) + b'\xff\xff' for n in range(H + H // 2))
live, beauty.Live = beauty.Live, Box
assert b.show(padded, W, H, (0, W + 2, (W + 2) * H, W + 2)) == 'shown'
assert seen[:2] == [(W, H, 1, 2), ([2, 0, 1, 0], 48)], seen
assert seen[2] == (bytes(range(1, 49)), W, H, (0, W, W * H, W)), seen[2]
b.close()
b.front = False
b.show(bytes(48), W, H, (0, W, W * H, W))
assert seen[3:5] == ['closed', (W, H, 0, 0)], seen[3:5]
b.turn = 90       # the phone turned to the right: the engine starts again for heads at the bottom edge
b.show(bytes(48), W, H, (0, W, W * H, W))
assert ('closed', (W, H, 0, 3)) == tuple(seen[-4:-2]) and b.side == (0, 3), seen[5:]
b.front = True
assert b.side == (1, 3)
b.front, b.turn = False, 0
beauty.Live = live

change_photo, beauty.change = beauty.change, lambda root, program, fds, *numbers: seen.append(numbers)
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / 'still.bin'
    for size, inside in ((8, 8), (4, 4)):       # as large as the photo will be, or half of it
        path.write_bytes(bytes(size * size * 3 // 2))
        seen.clear()
        b.iso = 400
        b.apply_nv12(path, 8, 8)
        assert seen == [(inside, inside, 0, 0, 2, 0, 1, 0, 400), (path, 8, 8)], seen
        seen.clear()
        beauty.Snap(3, Next()).apply_nv12(path, size, size)
        assert seen == [(size, size, 3), (path, size, size)], seen
beauty.change = change_photo



def video(film, picture, width, height, gap=0):
    """One picture of a video in a buffer like the camera's, with room between the planes. Returns it changed."""
    size, file = width * height, os.memfd_create('buffer')
    try:
        os.write(file, picture[:size] + bytes(gap) + picture[size:])
        film(file, width, height, 0, width, size + gap, width)
        done = os.pread(file, size * 2, 0)
        assert done[size:size + gap] == bytes(gap)
        return done[:size] + done[size + gap:]
    finally:
        os.close(file)


class Room:
    """In place of beauty.Live for a video: every byte plus the level"""
    off = False

    def __init__(self, *numbers):
        self.map = bytearray(numbers[0] * numbers[1] * 3 // 2)

    def run(self, levels):
        self.map[:] = bytes(v + levels[0] for v in self.map)
        return not self.off


beauty.fcntl = SimpleNamespace(ioctl=lambda *_: 0)       # these are not the camera's buffers
beauty.Live, film = Room, beauty.Film()
plain = bytes(range(48))
assert video(film, plain, W, H, 16) == plain and not film.live and film.photo() is None
film.level = 3
assert video(film, plain, W, H, 16) == bytes(v + 3 for v in plain) and film.photo().level == 3
film.live.off = True
assert video(film, plain, W, H, 16) == plain
beauty.Live = live
print('the way of a picture: ok')

if Gtk.init_check():        # without a filter the window gets the picture as it is
    from gi.repository import Gdk
    b.then, b.live, b.began = None, lambda levels, pixels: pixels, b.side
    y, u, v = 120, 100, 150
    texture = b.show(bytes([y] * 64 * 32 + [u, v] * 32 * 16), 64, 32, (0, 64, 64 * 32, 64))
    load = Gdk.TextureDownloader.new(texture)
    load.set_format(Gdk.MemoryFormat.R8G8B8A8)
    pixels = load.download_bytes()[0].get_data()[:3]
    want = y + 1.402 * (v - 128), y - .344136 * (u - 128) - .714136 * (v - 128), y + 1.772 * (u - 128)
    assert all(abs(a - c) <= 2 for a, c in zip(pixels, want)), (list(pixels), want)
    print('the window: ok')

if len(sys.argv) > 1:
    def picture(w, h, turn):
        """NV12 with the head at the top, or to the right as Front has it"""
        side = f'scale={h}:{w}:force_original_aspect_ratio=increase,crop={h}:{w},transpose=clock' if turn else \
            f'scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}'
        return subprocess.run(['ffmpeg', '-v', 'error', '-i', sys.argv[1], '-frames:v', '1', '-vf', side,
                               '-pix_fmt', 'nv12', '-f', 'rawvideo', '-'], check=True, capture_output=True).stdout

    def change(a, c, w, h):
        """Percent of the luma samples that changed"""
        return 100 * sum(p != q for p, q in zip(a[:w * h:31], c[:w * h:31])) / len(a[:w * h:31])

    b = beauty.Beauty()
    with tempfile.TemporaryDirectory(dir=os.environ['XDG_RUNTIME_DIR']) as tmp:
        path = Path(tmp) / 'still.bin'
        for w, h in ((3264, 2448), (6528, 4896)):
            photo = picture(w, h, True)
            for levels in ([2, 0, 0, 0], [8, 0, 0, 0], [0, 8, 0, 0], [0, 0, 8, 0], [0, 0, 0, 8]):
                path.write_bytes(photo)
                b.levels = levels
                start = time.monotonic()
                b.apply_nv12(path, w, h)
                took, part = time.monotonic() - start, change(photo, path.read_bytes(), w, h)
                print(f'photo {w}x{h} {levels}: {part:.1f} % changed, {took * 1e3:.0f} ms', flush=True)
                assert .1 < part < 40 and took < 3
                if w > 5000:
                    break
        path.write_bytes(photo := bytes([90] * 3264 * 2448 + [128] * 3264 * 1224))
        b.apply_nv12(path, 3264, 2448)
        assert path.read_bytes() == photo
        b.levels = [9, 0, 0, 0]                 # refused: the photo stays as it is
        path.write_bytes(photo := picture(3264, 2448, True))
        b.apply_nv12(path, 3264, 2448)
        assert path.read_bytes() == photo
        print('no face, and a refused photo: unchanged')
    w, h = 1440, 1080
    view, times = picture(w, h, True), []
    live = beauty.Live(w, h, 1, 2)
    for levels in ([0, 0, 0, 0], [2, 0, 0, 0], [0, 8, 0, 0], [0, 0, 8, 8]):
        for _ in range(40):
            start = time.monotonic()
            shown = live(levels, view)
            times.append((time.monotonic() - start) * 1e3)
            time.sleep(max(0, 1 / 30 - time.monotonic() + start))       # as fast as the camera
        print(f'viewfinder {levels}: {change(view, shown.raw, w, h):.1f} % changed')
        assert not live.off and (levels == [0] * 4 or shown.raw != view)
    live.close()
    times = sorted(times[1:])
    print(f'viewfinder: {times[len(times) // 2]:.1f} ms, 95 % below {times[len(times) * 95 // 100]:.1f}, longest {times[-1]:.1f}')
    assert times[len(times) // 2] < 25
    w, h, film, times = 1920, 1080, beauty.Film(), []
    view = picture(w, h, True)
    for film.level in (1, 4, 8):
        for _ in range(40):
            start = time.monotonic()
            shown = video(film, view, w, h)
            times.append((time.monotonic() - start) * 1e3)
            time.sleep(max(0, 1 / 30 - time.monotonic() + start))
        print(f'video, level {film.level}: {change(view, shown, w, h):.1f} % changed')
        assert not film.live.off and shown != view
    film.live.close()
    times = sorted(times[1:])
    print(f'video: {times[len(times) // 2]:.1f} ms with the test\'s own copies, 95 % below {times[len(times) * 95 // 100]:.1f}')
    with tempfile.NamedTemporaryFile(dir=os.environ['XDG_RUNTIME_DIR']) as still:
        still.write(view)
        still.flush()
        beauty.Snap(8, None).apply_nv12(still.name, w, h)
        assert Path(still.name).read_bytes() != view
print('PASS')
