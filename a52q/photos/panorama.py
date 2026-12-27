# SPDX-License-Identifier: GPL-3.0-or-later
"""Keep only overlapping keyframes. The preview and saved RGB pixels are upright."""
import ctypes as c
from datetime import datetime
import os
from pathlib import Path
import tempfile

import gi
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import GdkPixbuf, GLib

W, H = 1080, 1920
CW, CH = 1024, 1760
LIMIT = 12
LIB = Path(__file__).with_name('libpanorama.so')


def pixbuf(rgb, width, height):
    return GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(rgb), GdkPixbuf.Colorspace.RGB,
                                           False, 8, width, height, width * 3)


def preview(rgb):
    if len(rgb) != W * H * 3:
        raise ValueError('Unexpected panorama frame')
    return pixbuf(rgb, W, H).scale_simple(288, 512, GdkPixbuf.InterpType.BILINEAR).get_pixels()


def publish(folder, jpeg, name):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / name
    with tempfile.NamedTemporaryFile(dir=folder, prefix='.pano-') as fp:
        fp.write(jpeg)
        fp.flush()
        os.fsync(fp.fileno())
        os.link(fp.name, path)
    return path


class Sweep:
    def __init__(self):
        self.lib = c.CDLL(str(LIB))
        self.lib.pano_thumb.argtypes = [c.c_char_p, c.c_void_p]
        self.lib.pano_thumb.restype = None
        self.lib.pano_shift.argtypes = [c.c_void_p, c.c_void_p, c.POINTER(c.c_int)]
        self.lib.pano_refine.argtypes = [c.c_char_p, c.c_char_p, c.POINTER(c.c_int)]
        self.lib.pano_refine.restype = None
        self.lib.pano_draw.argtypes = [c.c_char_p, c.c_void_p] + [c.c_int] * 5
        self.frames = []
        self.direction = 0
        self.hint = 'Turn slowly left or right'

    def observe(self, rgb):
        if len(rgb) != W * H * 3:
            raise ValueError('Unexpected panorama frame')
        if len(self.frames) == LIMIT:
            return
        thumb = c.create_string_buffer((CW // 8) * (CH // 8))
        self.lib.pano_thumb(rgb, thumb)
        if not self.frames:
            check = (c.c_int * 2)()
            if not self.lib.pano_shift(thumb, thumb, check):
                self.hint = 'Find a brighter scene with more detail'
                return
            self.frames.append((0, 0, rgb, thumb))
            return
        x, y, previous, ref = self.frames[-1]
        delta = (c.c_int * 2)()
        if not self.lib.pano_shift(ref, thumb, delta):
            self.hint = 'Move back slowly · Find more detail'
            return
        if abs(delta[1]) > 80:
            self.hint = 'Tilt down' if delta[1] < 0 else 'Tilt up'
            return
        if abs(delta[0]) < 320:
            self.hint = self.prompt()
            return
        direction = 1 if delta[0] > 0 else -1
        if self.direction and self.direction != direction:
            self.hint = self.prompt()
            return
        self.lib.pano_refine(previous, rgb, delta)
        if abs(y + delta[1]) > 176:
            self.hint = 'Tilt down' if y + delta[1] < 0 else 'Tilt up'
            return
        self.frames.append((x + delta[0], y + delta[1], rgb, thumb))
        self.direction = direction
        self.hint = self.prompt()

    def prompt(self):
        return {0: 'Turn slowly left or right', 1: 'Keep turning right →',
                -1: '← Keep turning left'}[self.direction]

    def render(self):
        if len(self.frames) < 2:
            raise ValueError('No matching frames')
        frames = sorted(self.frames, key=lambda row: row[0])
        x0 = frames[0][0]
        top = max(y for _, y, _, _ in frames)
        h = CH + min(y for _, y, _, _ in frames) - top
        w = CW + frames[-1][0] - x0
        if not (CW < w <= 8000 and 1408 <= h <= CH):
            raise ValueError('Invalid sweep geometry')
        pixels = c.create_string_buffer(w * h * 3)
        end = 0
        for x, y, rgb, _ in frames:
            left = x - x0
            if not self.lib.pano_draw(rgb, pixels, w, h, left, top - y, end - left):
                raise ValueError('Invalid overlap')
            end = left + CW
        return pixbuf(pixels.raw, w, h)

    def save(self, folder):
        image = self.render()
        ok, data = image.save_to_bufferv('jpeg', ['quality'], ['95'])
        if not ok or not data.startswith(b'\xff\xd8') or not data.endswith(b'\xff\xd9'):
            raise RuntimeError('Panorama encoding failed')
        name = datetime.now().strftime('A52-panorama-%Y%m%d-%H%M%S-%f.jpg')
        return publish(folder, data, name)
