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
        if channel.camera == 'front' and case == 'ok':
            raw.write(b'\x00' * (306 * 3264) + b'\x26' * (918 * 3264) +
                      b'\xcb' * (918 * 3264) + b'\x00' * (306 * 3264) +
                      b'\x80' * (3264 * 1224))
            raw.flush()
        elif case != 'short':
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
        snap.COMMAND = root / 'photos/a52-photo'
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
        for case, mirror in ('ok', False), ('ok', True), ('wrong-sensor', False), ('wrong-sensor', True):
            shots = recorder.VideoPhotos(1080, 'front', folder, lambda _: None, mirror)
            shots.snap = snap.Channel('front')
            shots.snap.server.send(b'R')
            assert shots.request()
            respond(shots.snap, case)
            shots.requested.clear()
            shots.deliver(bytes([128]) * shots.size)
            shots.finish()
            path, = shots.saved
            data = sp.check_output(['ffmpeg', '-xerror', '-v', 'error', '-i', path,
                                    '-threads', '1', '-pix_fmt', 'gray', '-f', 'rawvideo', '-'])
            if case == 'ok':
                # Its first rows are dark. They are on the left, in a mirror on the right.
                left, right = (data[1835], data[0]) if mirror else (data[0], data[1835])
                assert len(data) == 3264 * 1836 and 10 < left < 60 and right > 180
                info = tags(path)
                assert (info[274], info[33434], info[34855]) == (8, (16000, 1_000_000), 200)
            else:
                assert len(data) == 1920 * 1080 and shots.snap.result is None
            print('PASS front', case, mirror)
        for camera, mode, size in [('front', 'full', '3264,1468'), ('front', 1440, '2448,2448'),
                                   ('main', 'full', '4624,2084')]:
            shots = recorder.VideoPhotos(mode, camera, folder, lambda _: None)
            shots.snap = snap.Channel(camera, mode)
            shots.snap.server.send(b'R')
            assert shots.request()
            respond(shots.snap, 'ok')
            shots.requested.clear()
            shots.deliver(None)
            shots.finish()
            path, = shots.saved
            dims = sp.check_output(['ffprobe', '-v', 'error', '-show_entries', 'stream=width,height',
                                    '-of', 'csv=p=0', path], text=True)
            assert dims.strip() == size
            assert tags(path)[274] == (8 if camera == 'front' else 6)
            print('PASS', camera, mode, size)


if __name__ == '__main__':
    test()
