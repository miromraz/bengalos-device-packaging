"""Private in-process CAMSS live shots. The camera never waits for the encoder."""
import array
import ctypes
import os
from pathlib import Path
import runpy
import socket
import struct
import tempfile
import time

RUNTIME = Path(__file__).resolve().parent / 'snap'
PHOTO = Path.home() / '.local/lib/a52-photo-8bd7283'
REPLY = struct.Struct('=6Q')
SIZE = 4624 * 3468 * 3 // 2
_library = None


def configure():
    # Load before libcamerasrc, in this process only. The matching IPA is
    # signed by this build. Leave unrelated camera processes on their own IPA.
    global _library
    if _library or not (RUNTIME / 'libcamera.so.0.7').is_file():
        return
    if os.uname().release != '7.4.0-sm7125-a52q-review32':
        return
    try:
        _library = ctypes.CDLL(str(RUNTIME / 'libcamera.so.0.7'))
    except OSError:
        return
    os.environ.update(LIBCAMERA_IPA_MODULE_PATH=str(RUNTIME / 'ipa'),
                      LIBCAMERA_IPA_PROXY_PATH=str(RUNTIME))


class Channel:
    def __init__(self):
        self.client, self.server = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.client.setblocking(False)
        self.ready = False
        self.press = None
        self.result = None

    def enable(self):
        os.environ.update(LIBCAMERA_CAMSS_SNAPSHOT_FD=str(self.server.fileno()),
                          LIBCAMERA_A52Q_TOOLS=str(PHOTO / 'tools'),
                          LIBCAMERA_A52Q_IPE='multi', A52Q_TUNING_VARIANT='samsung')

    def close(self):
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

    def photo(self):
        if self.press is None:
            return None
        deadline = time.monotonic() + 5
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
                if (len(fds) != 1 or os.fstat(fds[0]).st_size != SIZE or
                        not 0 <= sof - press <= 150_000_000 or
                        not 25_000_000 <= done - sof <= 41_000_000 or
                        not 1 <= exposure <= 35_000 or not 1 <= iso <= 65535):
                    break
                raw = os.pread(fds[0], SIZE, 0)
                if len(raw) != SIZE:
                    break
                photo = runpy.run_path(str(PHOTO / 'command'))
                header = photo['exif'](6, exposure, iso)
                # Full-width 16:9 cut from the calibrated 4:3 still. Keep
                # NV12 chroma centred and let the usual EXIF rotate it.
                base = os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}'
                with tempfile.TemporaryDirectory(dir=base, prefix='a52-shot-') as tmp:
                    folder = Path(tmp)
                    luma = 4624 * 3468
                    pad = 4624 * 432
                    view = memoryview(raw)
                    with (folder / 'still.bin').open('xb') as out:
                        out.write(view[pad:luma-pad])
                        out.write(view[luma+pad//2:-pad//2])
                    dest = folder / 'still.jpg'
                    photo['develop'](folder, 4624, 2604, dest, header)
                    jpeg = dest.read_bytes()
                self.result = (press, sof, done, seq, exposure, iso)
                return jpeg
            finally:
                for fd in fds:
                    os.close(fd)
        return None
