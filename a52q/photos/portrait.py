# SPDX-License-Identifier: GPL-3.0-or-later
"""Portrait photos of the A52. Main: the depth camera beside a running session. Front: a network that finds the person."""
from collections import deque
import ctypes as C
import fcntl
import glob
import mmap
import os
from pathlib import Path
import re
import select
import struct
import subprocess
import sys
import threading
import time

from beauty import change as blur, sandbox
import photo_session

ROOT = Path.home() / '.local/lib/a52-portrait/root'
FRONT_ROOT = Path.home() / '.local/lib/a52-portrait-front/root'
LEVEL = 5                                   # the default of the stock app, 0 to 7

SIZE = 2576, 1932
CAPTURE, MMAP, ERROR = 9, 1, 0x40           # V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE, V4L2_MEMORY_MMAP, V4L2_BUF_FLAG_ERROR
GRBG10, GRBG10P = 0x300a, struct.unpack('<I', b'pgAA')[0]
EXPOSURE, GAIN, VBLANK, HBLANK, RATE = 0x980911, 0x9e0903, 0x9e0901, 0x9e0902, 0x9f0902
BLACK = 64
DARK = 3.4e-6       # brightness of the middle grey for one line at gain 1, where Samsung says that there is not enough light
u32, u64 = C.c_uint32, C.c_uint64


class Plane(C.Structure):
    _fields_ = [('bytesused', u32), ('length', u32), ('mem_offset', u64), ('data_offset', u32), ('r', u32 * 11)]


class Buffer(C.Structure):
    _fields_ = [('index', u32), ('type', u32), ('bytesused', u32), ('flags', u32), ('field', u32), ('timestamp', C.c_int64 * 2),
                ('timecode', u32 * 4), ('sequence', u32), ('memory', u32), ('planes', C.c_void_p), ('length', u32), ('r', u32),
                ('request_fd', u32)]


def ioc(group, nr, size, way=3):
    return way << 30 | size << 16 | ord(group) << 8 | nr


QUERYBUF, QBUF, DQBUF = (ioc('V', n, C.sizeof(Buffer)) for n in (9, 15, 17))


class Media:
    """What media-ctl does here: links and pad formats by entity name."""

    def __init__(self):
        path, = [p for p in glob.glob('/sys/bus/media/devices/media*') if 'Camera Subsystem' in (Path(p) / 'model').read_text()]
        self.fd, self.ids, last = os.open('/dev/' + os.path.basename(path), os.O_RDWR), {}, 0
        while True:
            d = bytearray(struct.pack('<I', last | 1 << 31).ljust(256, b'\0'))
            try:
                fcntl.ioctl(self.fd, ioc('|', 1, 256), d)
            except OSError:
                break
            last, name = struct.unpack_from('<I32s', d)
            self.ids[name.split(b'\0')[0].decode()] = last, *struct.unpack_from('<2H', d, 52)
        self.nodes = {Path(p, 'name').read_text().strip(): '/dev/' + os.path.basename(p)
                      for p in glob.glob('/sys/class/video4linux/*')}

    def links(self, name):
        """(pad, other entity, its pad, on) of the data links that start or end here"""
        names, (ent, pads, count) = {v[0]: k for k, v in self.ids.items()}, self.ids[name]
        buf = C.create_string_buffer(max(1, 52 * count))
        fcntl.ioctl(self.fd, ioc('|', 2, 40), struct.pack('<I4x2Q16x', ent, 0, C.addressof(buf)))
        for i in range(count):
            a, pa, b, pb, flags = struct.unpack_from('<IH14xIH14xI', buf, 52 * i)
            if a == ent and not flags >> 28:
                yield pa, names[b], pb, flags

    def link(self, src, pad, dst, to, on=1):
        fcntl.ioctl(self.fd, ioc('|', 3, 52), struct.pack('<IHxxI8xIHxxI8xI8x', self.ids[src][0], pad, 0, self.ids[dst][0], to, 0, on))

    def format(self, name, pad):
        d = bytearray(struct.pack('<7I', 1, pad, *SIZE, GRBG10, 1, 0).ljust(88, b'\0'))
        fd = os.open(self.nodes[name], os.O_RDWR)
        try:
            fcntl.ioctl(fd, ioc('V', 5, 88), d)
        finally:
            os.close(fd)
        if struct.unpack_from('<3I', d, 8) != (*SIZE, GRBG10):
            raise OSError('depth camera format refused by ' + name)


class Depth:
    KEEP = 12       # pictures after the shutter, 400 ms
    ROWS = range(3, SIZE[1] - 1, 4)     # and the next one: a quarter size picture for the preview

    def __init__(self):
        self.media = self.video = self.sensor = None
        self.maps, self.shots, self.wanted, self.links = [], [], None, []
        self.recent = deque(maxlen=6)
        self.count = self.level = 0
        self.error = None
        self.stop = threading.Event()
        self.lock = threading.Lock()
        try:
            self.open()
            self.thread = threading.Thread(target=self.loop, daemon=True)
            self.thread.start()
        except BaseException:
            self.release()
            raise

    def control(self, cid):
        d = bytearray(struct.pack('<I', cid).ljust(68, b'\0'))
        fcntl.ioctl(self.sensor, ioc('V', 36, 68), d)
        return struct.unpack_from('<4i', d, 40)         # lowest, highest, step, default

    def set(self, cid, value):
        fcntl.ioctl(self.sensor, ioc('V', 28, 8), bytearray(struct.pack('<Ii', cid, value)))

    def open(self):
        m = self.media = Media()
        # Two sensors of this type: the depth one sits on the second CSI PHY, directly.
        name, = [n for n in m.ids if re.fullmatch(r'gc5035 [0-9]+-[0-9a-f]{4}', n)
                 and any(other == 'msm_csiphy1' for _, other, _, _ in m.links(n))]
        # A camera app that crashed leaves its links on. The kernel refuses to cut one that is running.
        for entity in ('msm_csid1', 'msm_vfe1_rdi0'):
            for pad, other, end, flags in m.links(entity):
                if flags & 3 == 1:                  # on, and not fixed
                    m.link(*((entity, pad, other, end) if pad else (other, end, entity, pad)), 0)
        for link in (('msm_csiphy1', 1, 'msm_csid1', 0), ('msm_csid1', 1, 'msm_vfe1_rdi0', 0)):
            m.link(*link)
            self.links.append(link)
        for entity, pad in ((name, 0), ('msm_csiphy1', 0), ('msm_csid1', 0), ('msm_csid1', 1), ('msm_vfe1_rdi0', 0)):
            m.format(entity, pad)
        self.sensor = os.open(m.nodes[name], os.O_RDWR)
        self.video = os.open(m.nodes['msm_vfe1_video0'], os.O_RDWR | os.O_NONBLOCK)
        fmt = bytearray(struct.pack('<I4x5I', CAPTURE, *SIZE, GRBG10P, 1, 0).ljust(208, b'\0'))
        fcntl.ioctl(self.video, ioc('V', 5, 208), fmt)
        w, h, code = struct.unpack_from('<3I', fmt, 8)
        self.bytes, self.stride = struct.unpack_from('<2I', fmt, 28)
        if (w, h, code) != (*SIZE, GRBG10P) or self.bytes < self.stride * h or self.stride < w * 5 // 4:
            raise OSError('depth picture format refused')
        need = bytearray(struct.pack('<5I', 4, CAPTURE, MMAP, 0, 0))
        fcntl.ioctl(self.video, ioc('V', 8, 20), need)
        for i in range(struct.unpack_from('<I', need)[0]):
            b, planes = self.buffer(i)
            fcntl.ioctl(self.video, QUERYBUF, b)
            self.maps.append(mmap.mmap(self.video, planes[0].length, offset=planes[0].mem_offset))
            fcntl.ioctl(self.video, QBUF, b)
        # Longest exposure without a lower frame rate; the brightness loop does the rest.
        self.set(VBLANK, self.control(VBLANK)[3])
        self.exposure, self.gains = self.control(EXPOSURE), self.control(GAIN)
        line = (SIZE[0] + self.control(HBLANK)[3]) / self.rate()
        self.line, self.readout = line, line * SIZE[1]
        self.lines, self.gain = self.exposure[1], self.gains[0]
        self.apply()
        fcntl.ioctl(self.video, ioc('V', 18, 4, 1), struct.pack('<i', CAPTURE))

    def rate(self):
        ctl = bytearray(struct.pack('<4I', RATE, 0, 0, 0) + bytes(4))
        array = C.create_string_buffer(bytes(ctl), 20)
        head = bytearray(struct.pack('<5I4xQ', 0, 1, 0, 0, 0, C.addressof(array)))
        fcntl.ioctl(self.sensor, ioc('V', 71, 32), head)
        return struct.unpack_from('<q', array, 12)[0]

    def buffer(self, i=0):
        planes = (Plane * 1)()
        return Buffer(index=i, type=CAPTURE, memory=MMAP, planes=C.addressof(planes), length=1), planes

    def apply(self):
        self.set(EXPOSURE, self.lines)
        self.set(GAIN, self.gain)

    def meter(self, data):
        """A coarse brightness loop: the depth search wants structure, not a picture. Every 64th row, the upper 8 bits."""
        sample = sorted(b for y in range(0, SIZE[1], 64)
                        for b in data[y * self.stride:y * self.stride + SIZE[0] * 5 // 4 - 4:80])
        middle, bright = sample[len(sample) // 2] - BLACK // 4, sample[len(sample) * 97 // 100] - BLACK // 4
        self.level = middle, bright
        want = min(45 / max(1, middle), 190 / max(1, bright))
        if .8 < want < 1.25:
            return
        total = self.lines * self.gain * max(.25, min(4, want))
        self.lines = round(max(self.exposure[0], min(self.exposure[1], total / self.gains[0])))
        self.gain = round(max(self.gains[0], min(self.gains[1], total / self.lines)))
        self.apply()

    def loop(self):
        try:
            last = time.monotonic()
            while not self.stop.is_set():
                if not select.select([self.video], [], [], .2)[0]:
                    if time.monotonic() - last > 2:
                        raise OSError('the depth camera sends nothing')
                    continue
                b, planes = self.buffer()
                fcntl.ioctl(self.video, DQBUF, b)
                last = time.monotonic()
                data = self.maps[b.index]
                # The driver stamps a raw picture when its last line is in memory.
                end = b.timestamp[0] + b.timestamp[1] / 1e6
                middle = end - self.readout - self.lines * self.line / 2
                if not b.flags & ERROR and planes[0].bytesused >= self.stride * SIZE[1]:
                    self.count += 1
                    with self.lock:
                        if self.wanted is not None and middle > self.wanted and len(self.shots) < self.KEEP:
                            self.shots.append((middle, self.lines, self.gain, data[:self.stride * SIZE[1]]))
                    if self.count % 4 == 0 and self.wanted is None:
                        self.meter(data)
                    if self.count % 2:
                        self.recent.append((middle, b''.join(data[y * self.stride:(y + 2) * self.stride] for y in self.ROWS)))
                b, _ = self.buffer(b.index)
                fcntl.ioctl(self.video, QBUF, b)
        except Exception as error:      # a photo without depth is a normal photo
            self.error = error

    @property
    def dark(self):
        """Below Samsung's limit for the preview, an APEX brightness of -2.4"""
        return bool(self.level) and max(self.level[0], .5) / (self.lines * self.gain) < DARK

    def press(self, stamp):
        """Keep the pictures after this moment, in seconds of the monotonic clock."""
        with self.lock:
            self.shots, self.wanted = [], stamp

    def nearest(self, moment):
        with self.lock:
            shots, self.shots, self.wanted = self.shots, [], None
        if self.error or not shots:
            raise OSError(self.error or 'no depth picture')
        return min(shots, key=lambda s: abs(s[0] - moment))

    def release(self):
        self.stop.set()
        if getattr(self, 'thread', None):
            self.thread.join(3)
        for m in self.maps:
            m.close()
        for fd in (self.video, self.sensor):
            if fd is not None:
                os.close(fd)                    # ends the stream
        if self.media:
            for link in reversed(self.links):
                try:
                    self.media.link(*link, 0)
                except OSError:
                    pass
            os.close(self.media.fd)



def around(photo, luma):
    """Turns an NV12 picture in its file by 180 degrees."""
    with mmap.mmap(photo.fileno(), luma * 3 // 2) as data:
        data[:luma] = data[:luma][::-1]
        data[luma:] = memoryview(data[luma:]).cast('H')[::-1].tobytes()


# Samsung's numbers and words for what the viewfinder shows
GUIDES = {0: 'Ready', 1: 'Stay within 1-1.5 m of subject.', 11: 'Get a little closer.', 31: 'Lens blocked or not enough light.', 41: 'Find a face.'}


class Live:
    """A private blur program for the preview. After any error the preview goes on without it."""

    def __init__(self, root, program, *numbers, fds=()):
        self.command, self.fds = sandbox(root, program, *fds, *numbers), fds
        self.process, self.off, self.state = None, False, None      # see GUIDES
        self.notes = os.memfd_create('notes')

    def __call__(self, head, pixels):
        if self.off:
            return pixels
        timer = None
        try:
            if not self.process:
                self.process = subprocess.Popen(self.command, pass_fds=self.fds, stdin=subprocess.PIPE,
                                                stdout=subprocess.PIPE, stderr=self.notes)
            timer = threading.Timer(3, self.process.kill)
            timer.start()
            self.process.stdin.write(head + pixels)
            self.process.stdin.flush()
            blurred = self.process.stdout.read(len(pixels))
            if len(blurred) != len(pixels):
                raise OSError('the program ended')
            # It says so when this changes.
            if said := re.search(rb'^guide (\d+)\n\Z', os.pread(self.notes, 16, max(0, os.fstat(self.notes).st_size - 16)), re.M):
                self.state = int(said[1])
            return blurred
        except OSError as error:
            print('portrait: preview without blur:', error, file=sys.stderr, flush=True)
            self.close()
            return pixels
        finally:
            if timer:
                timer.cancel()

    def close(self):
        if not self.off:
            os.close(self.notes)
        self.off, self.state = True, None
        if self.process:
            self.process.kill()
            self.process.communicate()


class Portrait(photo_session.Session):
    """A Main photo with a blurred background. Without a usable depth picture it stays the plain photo, as on stock."""
    missing = 'depth'
    guide = None        # see GUIDES
    direct = False
    tone, iso = None, 200       # publish() of a52-photo tells the photo's ISO
    LATE = .135     # seconds from the middle of a preview picture to its arrival here

    def __init__(self, complete):
        super().__init__('main', 'photo', None, complete)
        self.depth = self.problem = None
        self.plain = False
        self.level = LEVEL
        self.spot = self.face = None    # sharp point as a share of the sensor's width and height: touched, else found
        self.over = threading.Event()
        self.live = None

    def show(self, pixels):
        """The preview, blurred with the depth picture closest to it."""
        now, recent = time.monotonic(), list(self.depth.recent) if self.depth and not self.depth.error else ()
        if not recent or now - recent[-1][0] > .5:
            self.guide = None
            return pixels
        if not self.live:
            self.live = Live(ROOT, '/h/view', self.depth.stride, fds=(self.rows.fileno(),))
        os.pwrite(self.rows.fileno(), min(recent, key=lambda r: abs(r[0] - now + self.LATE))[1], 0)
        x, y = (min(size - 1, int(v * size)) for v, size in zip(self.spot or (.5, .5), (480, 360)))
        blurred = self.live(struct.pack('<3H', x, y, self.level), pixels)
        self.guide = 31 if self.live.state and self.depth.dark else self.live.state
        return blurred

    def run(self, pipeline, update, stop):
        with os.fdopen(os.memfd_create('rows'), 'w+b') as self.rows:
            try:
                super().run(pipeline, lambda pixels: update(self.show(pixels)), stop)
            finally:
                if self.live:
                    self.live.close()

    def settled(self):
        return bool(self.problem or self.depth and (self.depth.error or self.depth.count > 24))

    def begin(self):
        # The main camera sets up the shared video paths first.
        while not self.over.wait(.05):
            if self.ready:
                try:
                    self.depth = Depth()
                except Exception as error:
                    self.problem = error
                return

    def loop(self, *args):
        starter = threading.Thread(target=self.begin)
        starter.start()
        try:
            super().loop(*args)
        finally:
            self.over.set()
            starter.join()
            if self.depth:
                self.depth.release()

    def press(self, output, tone=None):
        self.tone, stamp = tone, time.monotonic()
        accepted = super().press(output, self)
        if accepted and self.depth:
            self.depth.press(stamp)
        return accepted

    def publish(self, raw, shot, request):
        # The largest face, as in the stock app. Rectangles are in pixels of the photo.
        line, = re.findall(r'^FaceDetectFaceRectangles = (.*)$', shot.stdout, re.M) or ['']
        faces = [[int(v) for v in f] for f in re.findall(r'\((-?\d+), (-?\d+)\)/(\d+)x(\d+)', line)]
        w, h = self.core['PHOTO_SIZE']
        x, y, fw, fh = max(faces, key=lambda f: f[2] * f[3], default=(0, 0, w, h))
        self.face = tuple(min(1, max(0, v)) for v in ((x + fw / 2) / w, (y + fh / 2) / h))
        self.details['faces'] = len(faces)
        return super().publish(raw, shot, request)

    def apply_nv12(self, path, w, h):
        """Called with the finished photo before it becomes a JPEG."""
        self.plain = True
        try:
            if not self.depth:
                raise OSError(self.problem or 'the depth camera has not started')
            first = self.details['first'] / 1e9
            middle, _, _, data = self.depth.nearest(first)
            if abs(middle - first) > .1:
                raise OSError('no depth picture close to the photo')
            with open(path, 'r+b') as photo, os.fdopen(os.memfd_create('depth'), 'w+b') as raw:
                raw.write(data)
                raw.flush()
                x, y = (min(size - 1, round(v * size)) for v, size in zip(self.spot or self.face, (w, h)))
                fds = photo.fileno(), raw.fileno()
                blur(ROOT, '/h/portrait', fds, self.depth.stride, self.level, x, y)
            self.plain = False
            self.details.update(depth=round((middle - first) * 1e3, 1))
        except (OSError, subprocess.SubprocessError) as error:
            print('portrait: plain photo:', error, file=sys.stderr, flush=True)
        if self.tone:       # beauty, on the back after the blur as on stock
            self.tone.iso = self.iso
            self.tone.apply_nv12(path, w, h)


class Front(photo_session.Session):
    """A Front photo with a blurred background. Without a face it stays the plain photo."""
    missing = 'face'
    guide = None        # see GUIDES
    direct = False
    tone, iso = None, 200       # publish() of a52-photo tells the photo's ISO
    restart = False
    watch = None                # gets every picture of the viewfinder before the blur

    def __init__(self, complete):
        super().__init__('front', 'photo', None, complete)
        self.plain = False
        self.level = LEVEL
        self.live = None

    def settled(self):
        return True

    def run(self, pipeline, update, stop):
        try:
            super().run(pipeline, lambda pixels: update(self.show(pixels)), stop)
        finally:
            if self.live:
                self.live.close()

    def show(self, pixels):
        if self.watch:
            self.watch(pixels)
        if self.live and self.began != self.turn:
            self.live.close()
            self.live = None
        if not self.live:
            # The pictures are upright and mirrored if the phone is upright: 270.
            self.began = self.turn
            self.live = Live(FRONT_ROOT, '/h/front', 360, 480, (270 - self.began) % 360)
            self.before = pixels
        blurred = self.live(bytes((self.level,)), pixels)
        # That is the picture before this one, and without a face it stayed as it was. With the slider at 0 it always does.
        self.guide = None
        if self.level and not self.live.off:
            self.guide = 41 if blurred == self.before else 0
        self.before = pixels
        return blurred

    def press(self, output, tone=None):
        self.tone = tone
        return super().press(output, self)

    def apply_nv12(self, path, w, h):
        self.plain = True
        if self.tone:       # beauty
            self.tone.iso = self.iso
            self.tone.apply_nv12(path, w, h)
        try:
            turn = self.details.get('turn', 0)
            with open(path, 'r+b') as photo:
                if turn == 90:      # the one direction that the program refuses: the picture stands on its head
                    around(photo, w * h)
                try:
                    blur(FRONT_ROOT, '/h/front', (photo.fileno(),), w, h, self.level, 270 if turn == 90 else turn)
                finally:
                    if turn == 90:
                        around(photo, w * h)
            self.plain = False
        except (OSError, subprocess.SubprocessError) as error:
            print('portrait: plain photo:', error, file=sys.stderr, flush=True)
