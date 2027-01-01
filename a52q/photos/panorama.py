# SPDX-License-Identifier: GPL-3.0-or-later
"""Panoramas: Stitcher with the engine of the stock camera app, and Sweep without it."""
import ctypes as c
from datetime import datetime
import fcntl
import mmap
import os
from pathlib import Path
import queue
import runpy
import struct
import subprocess
import sys
import tempfile
import threading
import time

import gi
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import GdkPixbuf, GLib

W, H = 1080, 1920
CW, CH = 1024, 1760
LIMIT = 12
LIB = Path(__file__).with_name('libpanorama.so')
ROOT = Path.home() / '.local/lib/a52-panorama/root'
STOCK = ROOT / 'h/pano'
DOWN, UP, LEFT, RIGHT = 1, 2, 3, 4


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


def titled():
    return datetime.now().strftime('A52-panorama-%Y%m%d-%H%M%S-%f.jpg')


class Stitcher:
    """
    One panorama with the engine of the stock camera app, in a closed box. The limits, the words and the picture that grows
    over the viewfinder are those of that app. It lays the guide out for a screen that is 360 units wide.
    """
    SIZE = W, H = 3840, 2160
    ANGLES = dict(main=(65, 39.4), wide=(105.3, 72.8))      # of the longer and the shorter side of the picture
    MOST, PATIENCE = 800, 20                # pictures, and seconds without a new one
    LOST = 'Pan slowly in any direction.'
    PLAIN = "Can't create panorama. Not enough detail in scene."

    def __init__(self, camera, lens='main'):
        """camera: a camera_view.Direct, whose pictures go to observe()"""
        self.camera, self.lens = camera, lens
        self.across, self.along = self.ANGLES[lens]
        self.widest = 320 if lens == 'wide' else 330        # degrees
        self.count = self.way = self.astray = self.searched = 0
        self.at, self.strip, self.angle, self.slow = (0, 0), None, 0, 0
        self.over, self.problem, self.process = False, self.LOST, None
        self.free, self.pictures = threading.Event(), queue.SimpleQueue()
        self.worker = threading.Thread(target=self.work)

    def start(self, turn):
        """turn: of the phone to the right, in degrees"""
        import beauty
        self.size = self.W * self.H * 3 // 2
        file = os.memfd_create('panorama')
        os.truncate(file, 2 * self.size)
        self.map = mmap.mmap(file, 2 * self.size)
        self.process = subprocess.Popen(beauty.sandbox(ROOT, '/h/pano', file, *self.SIZE, (90 + turn) % 360, self.across, self.along),
                                        pass_fds=(file,), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        os.close(file)
        self.light, self.newest = self.camera.hold(), time.monotonic()
        self.free.set()
        self.worker.start()

    def observe(self, picture):
        """A camera_view.Picture. Those that come while the engine works are left out."""
        if self.free.is_set():
            self.free.clear()
            self.pictures.put(picture)

    def work(self):
        try:
            while not self.over and (picture := self.pictures.get()):
                self.add(picture)
                self.free.set()
        except (OSError, struct.error, ValueError) as error:
            print('panorama:', error, file=sys.stderr, flush=True)
            self.over, self.problem = True, 'Panorama failed. Please try again.'

    def fill(self, picture):
        """Hands the engine the pixels."""
        import finder
        width, _, luma, row, chroma, chroma_row = picture.places
        if not width == row == chroma_row == self.W:
            raise ValueError('unexpected picture layout')
        size = self.W * self.H
        fcntl.ioctl(picture.fd, finder.SYNC, struct.pack('=Q', 1))       # start reading
        with mmap.mmap(picture.fd, chroma + size // 2, prot=mmap.PROT_READ) as pixels, memoryview(pixels) as rows:
            self.map[:size] = rows[luma:luma + size]
            self.map[size:self.size] = rows[chroma:chroma + size // 2]
        fcntl.ioctl(picture.fd, finder.SYNC, struct.pack('=Q', 5))       # end

    def add(self, picture):
        self.fill(picture)
        self.process.stdin.write(b'\1')
        self.process.stdin.flush()
        code, way, x, y, added, percent, width, height = struct.unpack('=8i', self.read(32))
        self.told(code, way, (x, y), added, percent)
        if added and width and self.way:
            self.grow(self.map[self.size:self.size + width * height * 3 // 2], width, height)

    def told(self, code, way, at, added, percent):
        """What the engine says about a picture"""
        now = time.monotonic()
        self.way = self.way or way
        self.at = at
        if added:
            self.count += 1
            self.newest = now
            if self.count > 1:
                self.problem = None
        self.astray = self.astray + 1 if code == 0x7001 else 0
        self.searched += not self.way
        if self.count > 1 and code > 0x8000 and code & 0xa1:        # shaking, sloping or too quick
            self.slow = now + 2
        if code in (0x7003, 0x7011) or self.astray > 75:            # nothing to hold on to, or the phone went back
            self.over = True
            self.problem = self.problem and self.PLAIN
        elif self.searched > 100 or now - self.newest > self.PATIENCE:
            self.over, self.problem = True, self.LOST                # stock keeps nothing then
        elif percent > 95 or self.count >= self.MOST:
            self.over = True

    def grow(self, pixels, width, height):
        """The panorama so far as a small NV21 picture, which lies on its side like the camera's"""
        from gi.repository import Gdk
        import finder
        make = Gdk.MemoryTextureBuilder()
        make.set_bytes(GLib.Bytes.new(pixels))
        make.set_width(width)
        make.set_height(height)
        make.set_format(Gdk.MemoryFormat.G8_R8B8_420)
        make.set_color_state(finder.camera_colours())
        for plane in (0, 1):
            make.set_offset(plane, plane * width * height)
            make.set_stride_for_plane(plane, width)
        self.strip = make.build()
        along, across = (height, width) if self.way > UP else (width, height)
        shape = self.W / self.H if self.way > UP else self.H / self.W       # of a picture, across the way
        self.angle = round(along / across * shape * (self.along if self.way > UP else self.across))
        if self.angle >= self.widest:
            self.over = True

    @property
    def hint(self):
        if time.monotonic() < self.slow:
            return 'Move slowly'
        return f'{self.angle}° of {self.widest}°' if self.strip else self.LOST

    def places(self, width, height):
        """Box, grown picture and the frame for the next one, each x, y, width and height, and how far off the way the phone is"""
        unit, side = width / 360, self.way > UP
        length = 340 * unit if side else height - 110 * unit
        step = length * (self.along if side else self.across) / self.widest       # one picture
        thick = step * (self.W / self.H if side else self.H / self.W)
        done, edge = length * self.angle / self.widest, 2 * unit
        start = ((width if side else height) - length) / 2
        across = ((height if side else width) - thick) / 2
        x, y = self.at[0] / self.W, self.at[1] / self.H         # to the bottom and to the right, seen upright
        ahead, beside = (y, x) if side else (x, y)
        back = self.way in (UP, LEFT)
        strip = start + length - done if back else start
        frame = (strip if back else strip + done - step) + step * ahead
        off = max(abs(beside), max(0, ahead if back else -ahead) / 2)
        rows = (start, across, length, thick), (strip + edge, across + edge, max(done - 2 * edge, 1), thick - 2 * edge), \
            (frame, across + thick * beside, step, thick)
        return *(rows if side else [(b, a, d, c) for a, b, c, d in rows]), off

    def draw(self, snapshot, width, height):
        """Over the viewfinder, in the middle"""
        from gi.repository import Gdk, Graphene, Gsk

        def colour(text):
            value = Gdk.RGBA()
            value.parse(text)
            return value

        def rect(x, y, w, h):
            return Graphene.Rect().init(x, y, w, h)

        if not self.strip:
            return
        box, strip, frame, off = self.places(width, height)
        snapshot.append_color(colour('rgba(34,34,34,.24)'), rect(*box))
        snapshot.save()
        snapshot.translate(Graphene.Point().init(strip[0] + strip[2], strip[1]))
        snapshot.rotate(90)
        snapshot.append_texture(self.strip, rect(0, 0, strip[3], strip[2]))
        snapshot.restore()
        mark = Gsk.RoundedRect()
        mark.init_from_rect(rect(*frame), 0)
        snapshot.append_border(mark, [4 * width / 360] * 4, [colour('#ffd90d' if off >= .3 else 'white')] * 4)

    def read(self, size):
        data = self.process.stdout.read(size)
        if len(data) != size:
            raise OSError('the engine ended')
        return data

    def rest(self):
        self.pictures.put(None)
        if self.worker.ident:
            self.worker.join()

    def save(self, folder, place=None):
        self.rest()
        self.process.stdin.write(b'\0')
        self.process.stdin.flush()
        size, _, _, turn = struct.unpack('=4i', self.read(16))
        jpeg = self.read(size)
        if jpeg[:2] != b'\xff\xd8':
            raise OSError('no photo')
        core = runpy.run_path(str(Path(__file__).with_name('a52-photo')))
        time_us, gain = self.light
        header = core['exif']({0: 1, 90: 6, 180: 3, 270: 8}[turn], time_us and round(time_us),
                              gain and round(gain * core['LENS'][self.lens][2]), camera=self.lens, place=place)
        return publish(folder, jpeg[:2] + header + jpeg[2:], titled())

    def close(self):
        if self.process:
            self.process.kill()
            self.rest()
            self.process.communicate()


class Sweep:
    """Keeps only overlapping keyframes. The preview and saved RGB pixels are upright."""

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

    @property
    def problem(self):
        return 'No overlap found. Turn slowly in good light.' if len(self.frames) < 2 else None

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
        return publish(folder, data, titled())
