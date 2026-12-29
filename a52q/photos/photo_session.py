# SPDX-License-Identifier: GPL-3.0-or-later
"""A live shot always needs a verified RAW. An unavailable auxiliary stream can keep previewing."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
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

HERE = Path(__file__).resolve().parent
LIB = HERE / 'session'
RUNTIME = Path.home() / '.local/lib/a52-photo-8bd7283'
SIZE = 360 * 480 * 3


@contextmanager
def converter(env, log):
    """Reuse Video's tuning cache. A missing worker leaves the cold converter in place."""
    script = LIB / 'video_snap.py'
    if env.get('LIBCAMERA_A52Q_IPE') != 'multi' or not script.is_file():
        yield ()
        return
    parent, child = socket.socketpair(type=socket.SOCK_SEQPACKET)
    with parent, child:
        with subprocess.Popen([sys.executable, '-B', script, str(child.fileno())],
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


def receive(channel, press):
    data, fds, flags, _ = socket.recv_fds(channel, 4096, 2)
    try:
        if flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC) or len(fds) != 1:
            raise ValueError('incomplete camera reply')
        times, metadata = data.decode().split('\n', 1)
        stamp, first, last = map(int, times.split())
        if stamp != press or not stamp <= first <= last <= time.monotonic_ns():
            raise ValueError('unmatched camera reply')
        return first, last, metadata, os.fdopen(fds.pop(), 'rb')
    finally:
        for fd in fds:
            os.close(fd)


class Session:
    restart = True      # without a RAW stream, a tap may restart the camera for a plain photo
    note = None         # what to say about a photo whose merge failed

    def __init__(self, camera, mode, settings, complete):
        self.camera, self.mode, self.settings = camera, mode or 'native', settings
        self.complete = complete
        self.lock = threading.Lock()
        self.ready = self.busy = self.closed = self.fallback = False
        self.channel = None
        self.details = {}
        self.history = ''
        self.core = runpy.run_path(str(HERE / 'a52-photo'))
        self.pending = None

    def press(self, output, tone=None):
        with self.lock:
            if self.closed or self.busy or not self.ready:
                return False
            stamp = time.monotonic_ns()
            self.channel.sendall(struct.pack('=Q', stamp))
            self.details = dict(press=stamp)
            self.request = stamp, datetime.now(), output, tone
            self.busy = True
            return True

    def finish(self, output):
        with self.lock:
            self.busy = False
        self.complete(output)

    def publish(self, raw, shot, request):
        stamp, when, output, tone = request
        camera, mode, settings = self.camera, self.mode, self.settings
        _, _, _, w, h, orientation = self.core['CAMERAS'][camera]
        if mode != 'native':
            w, h = self.core['FRONT_SIZE' if camera == 'front' else 'PHOTO_SIZE']
        with raw:
            self.note = None
            try:
                exposure, count, measured = self.core['confirm'](shot, camera, mode, w, h, settings)
            except ValueError:
                # After a failed merge the camera hands over a plainer picture. That beats losing the photo.
                if not re.search(r' photo: .*taking (?:one frame|the first|the picture without HDR)', shot.stderr):
                    raise
                self.note = 'Saved without HDR' if 'HDR photo: ' in shot.stderr else 'Saved from a single frame'
                exposure, count = int(re.search(r'^[ \t]*ExposureTime = (\d+)$', shot.stdout, re.M)[1]), 1
                measured = self.core['sensitivity'](camera, shot.stdout, shot.stderr)
            self.details.update(frames=count, exposure=exposure)
            if os.fstat(raw.fileno()).st_size != w * h * 3 // 2:
                raise ValueError('wrong image size')
            output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if shutil.disk_usage(self.folder).free < w * h * 3:
                raise OSError('insufficient temporary space')
            with tempfile.TemporaryDirectory(dir=self.folder) as tmp, \
                    tempfile.TemporaryDirectory(dir=output.parent, prefix='.a52-') as stage:
                # The encoder inherits just this private memfd. Reopen at
                # offset zero even when the sender left its fd at EOF.
                (Path(tmp) / 'still.bin').symlink_to(f'/proc/self/fd/{raw.fileno()}')
                self.details['validated'] = time.monotonic_ns()
                self.core['publish'](Path(tmp), stage, output, camera, w, h, orientation,
                                     exposure, getattr(settings, 'iso', None) or measured,
                                     getattr(settings, 'ev', None), when, tone, self.details, raw.fileno())
                self.details['saved'] = time.monotonic_ns()
        return output

    def run(self, pipeline, update, stop):
        scratch = os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')
        try:
            with tempfile.TemporaryDirectory(dir=scratch) as tmp, \
                    tempfile.TemporaryFile(dir=tmp) as log:
                self.folder = Path(tmp)
                parent, child = socket.socketpair(type=socket.SOCK_SEQPACKET)
                with parent, child, ThreadPoolExecutor(1) as worker:
                    self.channel = parent
                    env, _ = self.core['environment'](self.folder, self.camera, self.mode, self.settings, RUNTIME)
                    # The 1440x1080 PIX route leaves the ICP free for the still.
                    env.pop('LIBCAMERA_CAMSS_SENSOR_DELAYS', None)
                    env.update(LD_LIBRARY_PATH=f'{LIB}:{RUNTIME}', LIBCAMERA_IPA_MODULE_PATH=str(LIB / 'ipa'),
                               LIBCAMERA_CAMSS_PHOTO_SESSION=self.mode, LIBCAMERA_CAMSS_IPE_PREVIEW='0',
                               LIBCAMERA_CAMSS_SNAPSHOT_FD=str(child.fileno()), LIBCAMERA_LOG_NO_COLOR='1',
                               LIBCAMERA_CAMSS_FRAME_DURATION='1', GST_REGISTRY_FORK='no')
                    with converter(env, log) as fds, subprocess.Popen(
                            [sys.executable, '-B', __file__, pipeline],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                            pass_fds=(child.fileno(), *fds), cwd=tmp, env=env) as process:
                        child.close()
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
            if pending:
                future = self.pending
                self.finish(future.result() if future and not future.exception() else None)

    def loop(self, pipe, log, update, stop, worker):
        pixels = bytearray()
        hello = False
        first_rgb = None
        position = 0
        future = None
        last = time.monotonic()
        while True:
            if future and future.done():
                self.pending = None
                self.finish(None if future.exception() else future.result())
                future = None
            with self.lock:
                if stop.is_set() and not self.busy:
                    self.closed = True
                    return
            if time.monotonic() - last > (5 if first_rgb is not None else 20):
                raise TimeoutError('preview stalled')
            if self.busy and time.monotonic_ns() - self.request[0] > 60_000_000_000:
                raise TimeoutError('photo stalled')
            readable = select.select([pipe, self.channel], [], [], .025)[0]
            if pipe in readable:
                chunk = os.read(pipe.fileno(), SIZE - len(pixels))
                if not chunk:
                    raise RuntimeError('camera stopped')
                pixels.extend(chunk)
                if len(pixels) == SIZE:
                    update(bytes(pixels))
                    pixels.clear()
                    last = time.monotonic()
                    if first_rgb is None:
                        first_rgb = last
                    if hello and not self.fallback:
                        self.ready = True
                    elif not self.fallback and last - first_rgb >= 1:
                        if self.camera == 'main' or not self.restart:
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
            kinds = re.findall(r'Photo type (0x[0-9a-fA-F]+) at lux ', tail)
            self.details['kind'] = kinds[0] if kinds else 'single'
            try:
                first, final, metadata, raw = receive(self.channel, self.request[0])
            except ValueError:
                self.finish(None)
                raise
            self.details.update(first=first, last=final, received=time.monotonic_ns())
            shot = SimpleNamespace(stdout=metadata, stderr=self.history + tail)
            # Retain startup confirmations and any daemon failure, never an old merge.
            self.history = '\n'.join(line for line in shot.stderr.splitlines() if ' photo: ' not in line and any(
                key in line for key in ('Stock tuning ', 'Stock 3A daemon', '3A converged after ',
                                        'using the built-in AE', 'Lens to ', 'ERROR', 'FATAL'))) + '\n'
            self.pending = future = worker.submit(self.publish, raw, shot, self.request)


if __name__ == '__main__':
    import gst_run

    class Stop:
        @staticmethod
        def is_set():
            return bool(select.select([0], [], [], 0)[0])

    def frame(pixels):
        sys.stdout.buffer.write(pixels)
        sys.stdout.buffer.flush()

    gst_run.run(sys.argv[1], 86400, stop=Stop(), on_frame=frame, frame_bytes=SIZE)
