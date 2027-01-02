# SPDX-License-Identifier: GPL-3.0-or-later
"""A live shot always needs a verified RAW. An unavailable auxiliary stream can keep previewing."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta
import math
import os
from pathlib import Path
import re
import runpy
import select
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

import pro

HERE = Path(__file__).resolve().parent
LIB = HERE / 'session'
RUNTIME = Path.home() / '.local/lib/a52-photo-8bd7283'
CACHE = Path.home() / '.cache/a52-photo'
SIZE = 360 * 480 * 3
TUNING = {camera: f'/var/lib/a52q-camera/com.samsung.tuned.{name}.bin'
          for camera, name in (('front', 'sony_imx616'), ('wide', 'lsi_s5k3l6'), ('macro', 'lsi_gc5035_macro'))}


@contextmanager
def converter(env, log, camera='main'):
    """Reuse Video's tuning cache. A missing worker leaves the cold converter in place."""
    script = LIB / 'video_snap.py'
    if camera == 'main' and env.get('LIBCAMERA_A52Q_IPE') != 'multi' or not script.is_file():
        yield ()
        return
    parent, child = socket.socketpair(type=socket.SOCK_SEQPACKET)
    with parent, child:
        with subprocess.Popen([sys.executable, '-B', script, str(child.fileno()),
                               *([TUNING[camera]] if camera in TUNING else [])],
                              pass_fds=(child.fileno(),), env=env, stdout=log, stderr=log) as process:
            child.close()
            env['LIBCAMERA_CAMSS_SNAPSHOT_IPE_FD'] = str(parent.fileno())
            try:
                yield (parent.fileno(),)
            finally:
                parent.close()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()


def receive(channel, presses):
    data, fds, flags, _ = socket.recv_fds(channel, 4096, 2)
    try:
        if flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC) or len(fds) != 1:
            raise ValueError('incomplete camera reply')
        times, metadata = data.decode().split('\n', 1)
        stamp, first, last = map(int, times.split())
        if stamp not in presses or not stamp <= first <= last <= time.monotonic_ns():
            raise ValueError('unmatched camera reply')
        return stamp, first, last, metadata, os.fdopen(fds.pop(), 'rb')
    finally:
        for fd in fds:
            os.close(fd)


# Sizes in Samsung's app by shape, from its camera-feature.xml. Front has two angles: it starts with the narrow one, the
# wide one is 1× here and larger. The full sizes have only the wide one.
NARROW = 4000 / 3264
SHAPES = '3:4', '9:16', '1:1', 'Full'
SIZES = {('main', 'photo'): ((4624, 3468), (4624, 2604), (3472, 3472), (4624, 2084)),
         ('main', 'native'): ((9248, 6936), (9248, 5204), (6928, 6928), (9248, 4164)),
         ('wide', 'native'): ((4000, 3000), (4000, 2252), (2992, 2992), (4000, 1800)),
         ('macro', 'native'): ((2576, 1932), (2560, 1440), (1920, 1920), (2576, 1160)),
         ('front', 'photo'): ((3264, 2448), (3264, 1836), (2448, 2448), (3264, 1472)),
         ('front', 'wide'): ((4000, 3000), (4000, 2252), (2992, 2992), (4000, 1800)),
         ('front', 'native'): ((6528, 4896), (6528, 3672), (4896, 4896), (6528, 2936))}


def picture_size(camera, mode, shape=SHAPES[0], zoom=NARROW):
    kind = 'native' if mode == 'native' or camera in ('wide', 'macro') else 'photo'
    if (camera, kind) == ('front', 'photo') and zoom < NARROW - .01:
        kind = 'wide'
    return SIZES[camera, kind][SHAPES.index(shape)]


UPRIGHT = 1, 6, 3, 8        # Exif's words for a picture that has to be turned right by 0, 90, 180 and 270 degrees


def upright(word, camera, details):
    """Exif's word for a photo, from the one while the phone is upright, and whether it has to be mirrored first"""
    turn, mirrored = details.get('turn', 0) // 90, camera == 'front' and details.get('mirror', False)
    # As in Samsung's app: the back cameras turn along with the phone, Front against it, but not in a mirror.
    return UPRIGHT[(UPRIGHT.index(word) + (-turn if camera == 'front' and not mirrored else turn)) % 4], mirrored


class Burst:
    """Single pictures for as long as the shutter is held, as Samsung's app takes them: from every third frame."""
    LIMIT = 30
    AHEAD = 6       # asked for in advance: up to four at work in the camera, the others wait for their frame
    UNSAVED = 10    # of 24 MB each
    DARK = -4       # Samsung's lower limit, APEX brightness

    def __init__(self, name):
        self.name, self.when = name, datetime.now()
        self.asked, self.saves = {}, []
        self.first = self.until = None
        self.dark = False

    def ask(self, channel):
        waiting = len(self.asked) + sum(not save.done() for save in self.saves)
        while (self.until is None and len(self.asked) < self.AHEAD and waiting < self.UNSAVED and
               len(self.saves) + len(self.asked) < self.LIMIT):
            stamp = time.monotonic_ns()
            if stamp not in self.asked:
                channel.sendall(struct.pack('=2Q', stamp, 3))
                self.asked[stamp] = True
                waiting += 1

    def over(self):
        return (not self.asked and (self.until is not None or len(self.saves) == self.LIMIT) and
                all(save.done() for save in self.saves))

    def saved(self):
        return [save.result() for save in self.saves if not save.exception()]


# In the order of Samsung's menu, and libcamera's words for them
METERING = dict(centre='centre-weighted', matrix='matrix', spot='spot')


class Session:
    restart = True      # without a RAW stream, a tap may restart the camera for a plain photo
    note = None         # what to say about a photo whose merge failed
    direct = True       # the preview comes as the camera's own picture, not as small RGB ones
    view = tables = None
    zoom = 1
    shape = None        # None: the whole picture of the sensor
    burst = None
    count = 0           # pictures of this burst
    flash = 0           # 1: if it is dark, 2: always. Main only, the driver measures and fires it as stock does.
    turn = 0            # of the phone to the right, in degrees
    mirror = False      # save what Front sees as the viewfinder shows it
    place = None        # a Place that tells where the phone is
    mark = None         # with a watermark: its text or None, whether the date, and mark.apply()'s side, high and serif
    way = None          # see metering
    moved = False       # another scene than when a place was touched
    begun = steady = False      # exposure has begun to settle on it, has settled
    fixed = False       # exposure locked
    hdr = False         # HDR where stock would choose it: in much contrast, with Ultra-wide always

    def __init__(self, camera, mode, settings, complete):
        self.camera, self.mode, self.settings = camera, mode or 'native', settings
        self.complete = complete
        self.lock = threading.Lock()
        self.ready = self.busy = self.closed = False
        # The full size of Main and Front needs another sensor mode: the preview rests for about two seconds. In little
        # light the camera takes a normal photo, and this makes it larger.
        self.full = self.mode == 'native' and camera in ('main', 'front')
        self.fallback = False
        self.channel = None
        self.details = {}
        self.history = ''
        self.advice = None      # the mode that stock would suggest
        self.group = False      # two faces or more for a while
        self.faces = ()
        self.core = runpy.run_path(str(HERE / 'a52-photo'))
        self.pending = None

    def command(self, text):
        """Zoom and focus, see camera_view.py. The picture may be gone already."""
        if self.view:
            try:
                self.view.send(text.encode(), socket.MSG_DONTWAIT)
            except OSError:
                pass

    def magnify(self, zoom):
        self.zoom = zoom
        self.command(f'zoom {zoom:.3f}')

    def shift(self, colours):
        """Red and blue for the scene in view. Only parfocal can do that."""

    def focus(self, spot, keep=False, colour=False, light=None):
        """
        Samsung's focus and exposure follow this point of the sensor's picture, None: they choose.
        keep, colour: a locked exposure and white balance stay. light: the exposure follows this one instead.
        """
        if self.fixed:
            self.fix(keep, colour)
        self.moved = self.steady = self.begun = False
        self.command('focus' + ''.join(f' {v:.4f}' for v in (*(spot or ()), *(light or ()))))

    def fix(self, exposure, colour):
        """Whether exposure and white balance stay as they are now. The exposure still follows the EV."""
        self.fixed, mode, shot = exposure, 'manual' if exposure else 'auto', self.settings
        # What is set by hand in Pro is no concern of this.
        by_hand = (shot.shutter, shot.iso, shot.kelvin) if isinstance(shot, pro.Shot) else [None] * 3
        for value, setting in zip(by_hand, (f'exposure-time-mode {mode}', f'analogue-gain-mode {mode}', f'awb-enable {str(not colour).lower()}')):
            if value is None:
                self.command('set ' + setting)

    @property
    def metering(self):
        """In Pro: which of METERING the automatic exposure uses. None: the camera chooses."""
        return self.way

    @metering.setter
    def metering(self, way):
        if way != self.way:
            self.way = way
            self.command('set ae-metering-mode ' + METERING[way or 'centre'])

    def adjust(self, settings):
        """Takes the EV and Pro's focus while the camera runs. False: something else has changed, that needs a restart."""
        if not any(isinstance(s, pro.Shot) for s in (settings, self.settings)):
            self.settings = settings
            self.command(f'set exposure-value {settings.ev if settings else 0:g}')
            return True
        before = self.settings
        if not all(isinstance(s, pro.Shot) for s in (settings, before)) or replace(before, focus=settings.focus, ev=settings.ev) != settings:
            return False
        self.settings = settings
        if settings.ev != before.ev:
            self.command(f'set exposure-value {settings.ev:g}')
        if settings.focus is None and before.focus is not None:
            self.command('set af-mode continuous')
        elif settings.focus != before.focus:
            self.command('set af-mode manual')
            self.command(f'set lens-position {pro.dial(settings.focus):g}')
        return True

    def press(self, output, tone=None):
        with self.lock:
            if self.closed or self.busy or not self.ready:
                return False
            stamp = time.monotonic_ns()
            flash = self.flash if self.camera == 'main' and self.mode in ('photo', 'native', 'pro') else 0
            wish = flash | 4 * (self.hdr and not self.full and self.mode in ('photo', 'native'))
            self.channel.sendall(struct.pack('=2Q', stamp, wish) if wish else struct.pack('=Q', stamp))
            self.details = dict(press=stamp, zoom=self.zoom, shape=self.shape, turn=self.turn, mirror=self.mirror,
                                place=self.place and self.place.now(), mark=self.mark, metering=self.metering, locked=self.fixed)
            self.request = stamp, datetime.now(), output, tone
            self.busy = True
            return True

    def hold(self, name, tone=None):
        """The shutter is held down: take a burst until release(). name(1), name(2) and so on say where to."""
        with self.lock:
            if self.closed or self.busy or not self.ready or self.full or self.mode not in ('photo', 'native'):
                return False
            self.request = time.monotonic_ns(), tone
            self.note, self.count, self.burst = None, 0, Burst(name)
            self.details = dict(zoom=self.zoom, shape=self.shape, turn=self.turn, mirror=self.mirror,
                                place=self.place and self.place.now(), mark=self.mark, metering=self.metering, locked=self.fixed)
            self.busy = True
            return True

    def release(self):
        burst = self.burst
        if burst and burst.until is None:
            burst.until = time.monotonic_ns()

    def keep(self, stamp, first, metadata, raw, worker):
        """One picture of the burst has come."""
        burst = self.burst
        del burst.asked[stamp]
        if burst.saves and burst.until is not None and first > burst.until:
            raw.close()
            return
        exposure = int(re.search(r'^[ \t]*ExposureTime = (\d+)$', metadata, re.M)[1])
        iso = self.core['sensitivity'](self.camera, metadata, '')
        burst.first = burst.first or first
        if math.log2(self.core['LENS'][self.camera][0]**2 * 1e6 / exposure * 3.125 / iso) <= burst.DARK:
            burst.dark, burst.until = True, 0
        self.count += 1
        burst.saves.append(worker.submit(self.store, raw, burst.name(self.count), dict(self.details), exposure, iso,
                                         burst.when + timedelta(microseconds=(first - burst.first) // 1000), self.request[1]))

    def burst_over(self):
        burst, self.burst = self.burst, None
        saved = burst.saved()
        self.note = ('Too dark for more than one photo' if burst.dark else
                     f'{len(saved)} photo{"s" * (len(saved) != 1)} saved' + f', {self.count - len(saved)} lost' * (len(saved) < self.count))
        self.finish(saved[-1] if saved else None)

    def finish(self, output):
        with self.lock:
            self.busy = False
        self.complete(output)

    def publish(self, raw, shot, request):
        stamp, when, output, tone = request
        camera, mode, settings = self.camera, self.mode, self.settings
        if settings and self.details.get('locked'):
            settings = replace(settings, locked=True)
        w, h = self.core['size'](camera, mode)
        with raw:
            self.note = None
            taken = mode, w, h
            flash = re.search('^Flash = 1$', shot.stdout, re.M) is not None
            if self.full and os.fstat(raw.fileno()).st_size == w * h * 3 // 8:
                taken = 'photo', w // 2, h // 2
                self.note = f'Saved{" with flash" if flash else ". Little light"}: enlarged from {round(w * h / 4e6)} MP'
            try:
                if flash:       # one picture, no merge
                    raise ValueError
                exposure, count, measured = self.core['confirm'](shot, camera, *taken, settings)
            except ValueError:
                # After a failed merge the camera hands over a plainer picture. That beats losing the photo.
                if not flash and not re.search(r' photo: .*taking (?:one frame|one without|the first|the picture without HDR)', shot.stderr):
                    raise
                if not flash:
                    self.note = 'Saved without HDR' if 'HDR photo: ' in shot.stderr else 'Saved from a single frame'
                exposure, count = int(re.search(r'^[ \t]*ExposureTime = (\d+)$', shot.stdout, re.M)[1]), 1
                measured = self.core['sensitivity'](camera, shot.stdout, shot.stderr)
            self.details.update(frames=count, exposure=exposure)
            if os.fstat(raw.fileno()).st_size != taken[1] * taken[2] * 3 // 2:
                raise ValueError('wrong image size')
            return self.store(raw, output, self.details, exposure, getattr(settings, 'iso', None) or measured, when, tone, flash)

    def store(self, raw, output, details, exposure, iso, when, tone=None, flash=False):
        camera, mode, shape = self.camera, self.mode, details.get('shape')
        w, h = self.core['size'](camera, mode)
        orientation, mirrored = upright(self.core['CAMERAS'][camera][5], camera, details)
        with raw:
            output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if shutil.disk_usage(self.folder).free < w * h * 3:
                raise OSError('insufficient temporary space')
            with tempfile.TemporaryDirectory(dir=self.folder) as tmp, \
                    tempfile.TemporaryDirectory(dir=output.parent, prefix='.a52-') as stage:
                # The encoder inherits just this private memfd. Reopen at
                # offset zero even when the sender left its fd at EOF.
                (Path(tmp) / 'still.bin').symlink_to(f'/proc/self/fd/{raw.fileno()}')
                details['validated'] = time.monotonic_ns()
                words = None
                if details.get('mark'):
                    import mark
                    name, date, *where = details['mark']
                    words = mark.words(name, date, when), *where
                output = self.core['publish'](Path(tmp), stage, output, camera, w, h, orientation,
                                     exposure, iso, getattr(self.settings, 'ev', None), when, tone, details, raw.fileno(),
                                     details['zoom'], shape and picture_size(camera, mode, shape, details['zoom']), flash, mirrored,
                                     details.get('place'), words)
                details['saved'] = time.monotonic_ns()
        return output

    def run(self, pipeline, update, stop):
        scratch = os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')
        try:
            with tempfile.TemporaryDirectory(dir=scratch) as tmp, \
                    tempfile.TemporaryFile(dir=tmp) as log:
                self.folder = Path(tmp)
                parent, child = socket.socketpair(type=socket.SOCK_SEQPACKET)
                view, lender = socket.socketpair(type=socket.SOCK_SEQPACKET)
                with parent, child, view, lender, ThreadPoolExecutor(4) as worker:
                    self.channel, self.view = parent, view
                    mode = 'photo' if self.full else self.mode
                    env, _ = self.core['environment'](self.folder, self.camera, mode, self.settings, RUNTIME)
                    # The 1440x1080 PIX route leaves the ICP free for the still.
                    env.pop('LIBCAMERA_CAMSS_SENSOR_DELAYS', None)
                    env.update(LD_LIBRARY_PATH=f'{LIB}:{RUNTIME}', LIBCAMERA_IPA_MODULE_PATH=str(LIB / 'ipa'),
                               LIBCAMERA_CAMSS_IPE_PREVIEW='0', LIBCAMERA_LOG_NO_COLOR='1',
                               LIBCAMERA_CAMSS_FRAME_DURATION='1', GST_REGISTRY_FORK='no')
                    env.update(LIBCAMERA_CAMSS_PHOTO_SESSION=self.mode,
                               LIBCAMERA_CAMSS_SNAPSHOT_FD=str(child.fileno()))
                    if self.full:
                        env['LIBCAMERA_CAMSS_FULL_SIZE'] = 'native'
                    if (LIB / 'config').is_dir():       # Main's tuning with the lens shading of the flash
                        env['LIBCAMERA_IPA_CONFIG_PATH'] = str(LIB / 'config')
                    if (LIB / 'libgstlibcamera.so').is_file():
                        # Ours before the system's. Kept between starts, as listing all plugins takes 0.6 s.
                        CACHE.mkdir(mode=0o700, parents=True, exist_ok=True)
                        env.update(GST_PLUGIN_PATH_1_0=str(LIB), GST_REGISTRY=str(CACHE / 'gstreamer.bin'))
                    with converter(env, log, self.camera) as fds, subprocess.Popen(
                            [sys.executable, '-B', __file__, pipeline, str(lender.fileno())],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                            pass_fds=(child.fileno(), lender.fileno(), *fds), cwd=tmp, env=env) as process:
                        child.close()
                        lender.close()
                        try:
                            self.loop(process.stdout, log, update, stop, worker)
                        finally:
                            try:
                                process.communicate(timeout=12)
                            except subprocess.TimeoutExpired:
                                process.kill()
                        if process.wait():
                            raise RuntimeError('preview failed')
        finally:
            with self.lock:
                self.closed = True
                pending = self.busy
            if self.burst:
                self.burst_over()
            elif pending:
                future = self.pending
                self.finish(future.result() if future and not future.exception() else None)

    def loop(self, pipe, log, update, stop, worker):
        pixels = bytearray()
        hello = False
        first_rgb = None
        unzoomed = 0
        position = heard = 0
        future = None
        # The preview rests while a photo is exposed.
        longest = 2 * (getattr(self.settings, 'us', None) or 0) / 1e6
        last = time.monotonic()
        while True:
            if future and future.done():
                self.pending = None
                self.finish(None if future.exception() else future.result())
                future = None
            if self.burst:
                self.burst.ask(self.channel)
                if self.burst.over():
                    self.burst_over()
            with self.lock:
                if stop.is_set() and not self.busy:
                    self.closed = True
                    return
            if time.monotonic() - last > (5 + longest if first_rgb is not None else 20):
                raise TimeoutError('preview stalled')
            if self.busy and time.monotonic_ns() - self.request[0] > 60_000_000_000:
                raise TimeoutError('photo stalled')
            readable = select.select([pipe, self.channel] + ([self.view] if self.view else []), [], [], .025)[0]
            shown = None
            if self.view in readable:
                data, fds, *_ = socket.recv_fds(self.view, 64, 1)
                if not data:
                    raise RuntimeError('camera stopped')
                import finder
                shown = finder.picture(self.view, data, *fds, self.tables)
            if pipe in readable:
                chunk = os.read(pipe.fileno(), SIZE - len(pixels))
                if not chunk:
                    raise RuntimeError('camera stopped')
                pixels.extend(chunk)
                if len(pixels) == SIZE:
                    shown = bytes(pixels)
                    pixels.clear()
            if (size := os.fstat(log.fileno()).st_size) > heard:
                news = os.pread(log.fileno(), size - heard, heard)
                for word in re.findall(rb'Stock suggests (\w+)', news):
                    self.advice = word.decode()
                self.group = self.group or b'Stock sees a group' in news
                for word in re.findall(rb'Touched scene (\w+)', news):
                    # The first 'done' after a touch may still be about the one before.
                    self.begun = self.begun or word != b'done'
                    self.moved, self.steady = word == b'changed', word == b'done' and self.begun
                heard = size
            if shown:
                last = time.monotonic()
                if first_rgb is None:
                    first_rgb = last
                    if self.zoom > 1:
                        # The camera has eight pictures under way without it.
                        unzoomed = 10
                        self.magnify(self.zoom)
                if unzoomed:
                    unzoomed -= 1
                    continue
                update(shown)
                if hello and not self.fallback:
                    self.ready = True
                elif not self.fallback and last - first_rgb >= 1:
                    if self.camera == 'main' and not self.full or not self.restart:
                        raise RuntimeError(f'no {self.camera} RAW stream')
                    # Keep using PIX. Only a future tap may request a cold
                    # shot. Never retry a shot after accepting its press.
                    self.fallback = True
                    print(f'{self.camera}: no RAW ready after 1 s of preview, restart on shutter',
                          file=sys.stderr, flush=True)
            if self.channel not in readable:
                continue
            if not hello:
                if self.channel.recv(64) != b'R':
                    raise RuntimeError('no RAW stream')
                hello = True
                continue
            if not self.busy or future:
                raise RuntimeError('unexpected reply')
            end = os.fstat(log.fileno()).st_size
            tail = os.pread(log.fileno(), end - position, position).decode(errors='replace')
            position = end
            try:
                stamp, first, final, metadata, raw = receive(self.channel, self.burst.asked if self.burst else self.request[:1])
            except ValueError:
                if not self.burst:
                    self.finish(None)
                raise
            shot = SimpleNamespace(stdout=metadata, stderr=self.history + tail)
            # Retain startup confirmations and any daemon failure, never an old merge. A photo of the full size starts
            # the camera again, so without their times and once.
            self.history = '\n'.join(dict.fromkeys(
                re.sub(r'^\[[^]]*\] \[\d+\] *', '', line) for line in shot.stderr.splitlines()
                if ' photo: ' not in line and any(
                    key in line for key in ('Stock tuning ', 'Stock 3A daemon', '3A converged after ',
                                            'using the built-in AE', 'Lens to ', 'ERROR', 'FATAL')))) + '\n'
            if self.burst:
                self.keep(stamp, first, metadata, raw, worker)
                continue
            kind = re.search(r'Photo type (0x[0-9a-fA-F]+) at lux ([0-9.]+), DRC gain ([0-9.]+)', tail) or ('', 'single', 0, 1)
            self.details.update(kind=kind[1], lux=float(kind[2]), drc=float(kind[3]), first=first, last=final, received=time.monotonic_ns())
            self.pending = future = worker.submit(self.publish, raw, shot, self.request)


if __name__ == '__main__':
    import camera_view
    camera_view.serve(sys.argv[1], socket.socket(fileno=int(sys.argv[2])), 0, sys.stdout.buffer)
