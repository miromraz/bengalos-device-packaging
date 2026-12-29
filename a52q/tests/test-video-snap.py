"""Replay a private CAMSS reply and several failures without camera hardware."""
import array
import os
from pathlib import Path
import socket
import struct
import subprocess as sp
import sys
import tempfile
import threading

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'recording'))
from jpeg_tags import tags
import recorder
import video_snap as snap


def respond(channel, case):
    stamp, = struct.unpack('=Q', channel.server.recv(8))
    if case == 'late':
        sof = stamp + 150_000_001
    else:
        sof = stamp + 31_000_000
    reply = snap.REPLY.pack(stamp, sof, sof + 33_000_000, 61, 16000, 200)
    if case == 'failed':
        channel.server.send(reply)
        return
    with tempfile.TemporaryFile() as raw:
        if case != 'short':
            raw.write(b'\x00' * (432 * 4624) + b'\x26' * (1302 * 4624) +
                      b'\xcb' * (1302 * 4624) + b'\x00' * (432 * 4624) +
                      b'\x80' * (snap.SIZE // 3))
            raw.flush()
        channel.server.sendmsg([reply], [(socket.SOL_SOCKET, socket.SCM_RIGHTS,
                                          array.array('i', [raw.fileno()]))])


def test():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        snap.PHOTO = folder
        os.environ['XDG_RUNTIME_DIR'] = tmp
        (folder / 'command').symlink_to(root / 'photos/a52-photo')
        for height, case in [(1080, 'ok'), (2160, 'ok'), (2160, 'slow'), (1080, 'short'), (1080, 'timeout'),
                             (1080, 'failed'), (2160, 'late'), (1080, 'missing')]:
            shots = recorder.VideoPhotos(height, 'main', folder, lambda _: None)
            shots.snap = snap.Channel()
            if case != 'missing':
                shots.snap.server.send(b'R')
            assert shots.request() and not shots.request()
            if case == 'slow':
                timer = threading.Timer(5.1, respond, args=(shots.snap, case))
                timer.start()
            elif case == 'timeout':
                snap.REPLY_TIMEOUT = .05
            elif case != 'missing':
                respond(shots.snap, case)
            shots.requested.clear()
            shots.deliver(bytes([128]) * shots.size)
            shots.finish()
            snap.REPLY_TIMEOUT = 12
            if case == 'slow':
                timer.join()
            path, = shots.saved
            assert path.stat().st_mode & 0o777 == 0o600
            data = sp.check_output(['ffmpeg', '-xerror', '-v', 'error', '-i', path,
                                    '-threads', '1', '-pix_fmt', 'gray', '-f', 'rawvideo', '-'])
            if case in ('ok', 'slow'):
                assert len(data) == 4624 * 2604 and data[0] > 180 and 10 < data[2603] < 60
                info = tags(path)
                assert (info[274], info[33434], info[34855]) == (6, (16000, 1_000_000), 200)
            else:
                assert len(data) == height * shots.width and shots.snap.result is None
            print('PASS', height, case)


if __name__ == '__main__':
    test()
