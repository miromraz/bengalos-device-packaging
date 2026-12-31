"""Private in-process CAMSS live shots. The camera never waits for the encoder."""
import array
import ctypes
import mmap
import os
from pathlib import Path
import re
import runpy
import socket
import struct
import subprocess
import sys
import tempfile
import time

RUNTIME = Path(__file__).resolve().parent / 'snap'
PHOTO = Path.home() / '.local/lib/a52-photo-8bd7283'
COMMAND = Path.home() / '.local/lib/a52-photo-ui/a52-photo'
position = lambda: None         # where the phone is, see place.py. For clips and their photos.
CACHE = Path.home() / '.cache/a52-video'
REPLY = struct.Struct('=6Q')
SIZE = 4624 * 3468 * 3 // 2
_library = None


def configure():
    # Load before libcamerasrc, in this process only. The matching IPA is
    # signed by this build. Leave unrelated camera processes on their own IPA.
    global _library
    if _library or not (RUNTIME / 'libcamera.so.0.7').is_file():
        return
    # Images from review32 on have the drivers.
    image = re.fullmatch(r'7\.4\.0-sm7125-a52q-review(\d+)', os.uname().release)
    if not image or int(image[1]) < 32:
        return
    try:
        _library = ctypes.CDLL(str(RUNTIME / 'libcamera.so.0.7'))
    except OSError:
        return
    os.environ.update(LIBCAMERA_IPA_MODULE_PATH=str(RUNTIME / 'ipa'),
                      LIBCAMERA_IPA_PROXY_PATH=str(RUNTIME))
    if (RUNTIME / 'libgstlibcamera.so').is_file():
        # Keeps zoom and focus while streaming. Before the system's, so with a plugin list of its own.
        CACHE.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.environ.update(GST_PLUGIN_PATH_1_0=str(RUNTIME), GST_REGISTRY=str(CACHE / 'gstreamer.bin'))


# IPC is confined to this recording. Keep the converter's immutable tuning
# cache in a separate process, away from the viewfinder's Python callbacks.
TRIGGERS = struct.Struct('=4d')
REPLY_TIMEOUT = 12


def ipe_worker(fd, tuning=None):
    """Settings for a single picture of Main, or of the camera with this tuning file."""
    with socket.socket(fileno=fd) as peer:
        start = time.monotonic_ns()
        tools = Path(os.environ['LIBCAMERA_A52Q_TOOLS'])
        sys.path.insert(0, str(tools/'cameras/ipe'))
        if tuning:
            sys.path.insert(0, str(tools/'cameras/cams4'))
            import still

            def controls(values):
                return still.ipe(tuning, *values)
        else:
            import ipe_params
            tuning = os.environ.get('LIBCAMERA_A52Q_TUNING',
                                    '/var/lib/a52q-camera/com.samsung.tuned.lsi_s5kgw1p.bin')

            def controls(values):
                modules = ipe_params.generate(tuning, *values, npass=4, tf=True)
                return ipe_params.records(ipe_params.controls(modules))

        # Populate exactly the caches used for a single RAW still. Never reuse
        # the resulting controls. Gain, lux, CCT and DRC are per exposure.
        controls((1., 125., 4300., 1.))
        print(f'SNAP IPE-preload {(time.monotonic_ns()-start)//1000} us', flush=True)
        while data := peer.recv(TRIGGERS.size + 1):
            if len(data) != TRIGGERS.size:
                return
            try:
                peer.sendall(controls(TRIGGERS.unpack(data)))
            except BrokenPipeError:
                return


def copy_range(src, dest, offset, length):
    while length:
        count = os.sendfile(dest, src, offset, length)
        if not count:
            raise OSError('short still plane')
        offset += count
        length -= count


def location():
    """What ffmpeg needs to write the position into a clip"""
    at = position()
    return ['-metadata', f'location={at[0]:+08.4f}{at[1]:+09.4f}/'] if at else []


def right(camera, turn, mirror=False):
    """
    How far a camera's picture has to turn right to be upright while the phone itself is turned right by so many degrees.
    As in Samsung's app the back cameras turn along with the phone, Front against it, but not in a mirror.
    """
    return (90 + turn if camera != 'front' else 270 + turn if mirror else 270 - turn) % 360


class Channel:
    def __init__(self, camera='main', mode=1080):
        self.camera = camera
        self.mode = mode
        self.client, self.server = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.client.setblocking(False)
        self.worker = self.ipe = None
        self.ready = False
        self.press = None
        self.result = None

    def enable(self):
        os.environ.update(LIBCAMERA_CAMSS_SNAPSHOT_FD=str(self.server.fileno()),
                          LIBCAMERA_A52Q_TOOLS=str(PHOTO / 'tools'),
                          LIBCAMERA_A52Q_IPE='multi', A52Q_TUNING_VARIANT='samsung')

        if self.camera != 'main' or not (PHOTO/'tools/cameras/ipe/ipe_params.py').is_file():
            return
        try:
            self.ipe, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            with child:
                self.worker = subprocess.Popen([sys.executable, '-B', __file__, str(child.fileno())],
                                               pass_fds=(child.fileno(),))
            os.environ['LIBCAMERA_CAMSS_SNAPSHOT_IPE_FD'] = str(self.ipe.fileno())
        except OSError:
            # The library still has its ordinary per-shot converter.
            pass

    def close(self):
        os.environ.pop('LIBCAMERA_CAMSS_SNAPSHOT_IPE_FD', None)
        if self.ipe:
            self.ipe.close()
        if self.worker:
            try:
                self.worker.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.worker.kill()
                self.worker.wait()
        os.environ.pop('LIBCAMERA_CAMSS_SNAPSHOT_FD', None)
        self.client.close()
        self.server.close()

    def request(self):
        self.result = self.press = None
        try:
            self.client.setblocking(False)
            if not self.ready:
                self.ready = self.client.recv(1) == b'R'
            if self.ready:
                stamp = time.monotonic_ns()
                self.client.send(struct.pack('=Q', stamp))
                self.press = stamp
        except OSError:
            pass

    def photo(self, zoom=1, look=None, turn=0, mirror=False):
        if self.press is None:
            return None
        deadline = time.monotonic() + REPLY_TIMEOUT
        while time.monotonic() < deadline:
            self.client.settimeout(max(.001, deadline - time.monotonic()))
            data, control, flags, _ = self.client.recvmsg(
                REPLY.size, socket.CMSG_SPACE(4), socket.MSG_CMSG_CLOEXEC)
            fds = array.array('i')
            for level, kind, value in control:
                if (level, kind) == (socket.SOL_SOCKET, socket.SCM_RIGHTS):
                    fds.frombytes(value)
            try:
                if len(data) != REPLY.size or flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
                    break
                press, sof, done, seq, exposure, iso = REPLY.unpack(data)
                if press != self.press:
                    continue
                if self.camera == 'front':
                    width, rows = 3264, 2448
                    visible = {1440: 2448, 'full': 1468}.get(self.mode, 1836)
                else:
                    width, rows = 4624, 3468
                    visible = 2084 if self.mode == 'full' else 2604
                columns = visible if self.mode == 1440 else width
                luma = width * rows
                if (len(fds) != 1 or os.fstat(fds[0]).st_size != luma*3//2 or
                        not 0 <= sof - press <= 150_000_000 or
                        not 25_000_000 <= done - sof <= 41_000_000 or
                        not 1 <= exposure <= 35_000 or not 1 <= iso <= 65535):
                    break
                received = time.monotonic_ns()
                print(f'SNAP press-to-reply {(received-press)//1000} us')
                photo = runpy.run_path(str(COMMAND))
                header = photo['exif']((1, 6, 3, 8)[right(self.camera, turn, mirror) // 90], exposure, iso, camera=self.camera, zoom=zoom,
                                       place=position())
                # Centre cuts on even coordinates keep NV12 chroma aligned.
                base = os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}'
                with tempfile.TemporaryDirectory(dir=base, prefix='a52-shot-') as tmp:
                    folder = Path(tmp)
                    pad = width * ((rows-visible)//2)
                    with (folder / 'still.bin').open('xb') as out:
                        if columns == width and not mirror:
                            copy_range(fds[0], out.fileno(), pad, luma-2*pad)
                            copy_range(fds[0], out.fileno(), luma+pad//2, luma//2-pad)
                        else:
                            left = (width-columns)//2
                            with mmap.mmap(fds[0], luma*3//2, access=mmap.ACCESS_READ) as src:
                                for first, end in (pad, luma-pad), (luma+pad//2, luma*3//2-pad//2):
                                    starts = range(first+left, end, width)
                                    for pos in reversed(starts) if mirror else starts:
                                        out.write(src[pos:pos+columns])
                    if look:
                        look.apply_nv12(folder / 'still.bin', columns, visible)
                    cropped = time.monotonic_ns()
                    dest = folder / 'still.jpg'
                    photo['develop'](folder, columns, visible, dest, header, zoom=zoom)
                    jpeg = dest.read_bytes()
                    print(f'SNAP crop+EXIF {(cropped-received)//1000} us, '
                          f'JPEG {(time.monotonic_ns()-cropped)//1000} us')
                self.result = (press, sof, done, seq, exposure, iso)
                return jpeg
            finally:
                for fd in fds:
                    os.close(fd)
        return None


if __name__ == '__main__':
    ipe_worker(int(sys.argv[1]), *sys.argv[2:])
