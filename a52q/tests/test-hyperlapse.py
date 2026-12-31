#!/usr/bin/env python3
"""Exercise fixed and automatic speed, interrupted save and MP4 with synthetic pictures."""
import os
from pathlib import Path
import socket
import subprocess as sp
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

base = Path(__file__).resolve().parents[1] / 'recording'
sys.path.insert(0, str(base))
import gyro_record as gyro
import recorder


class Worker:
    returncode = 0

    def __init__(self, sources, auto=False, night=False, speed=4):
        choices = []
        index = 0
        while index < sources:
            step = speed if not auto or index < 30 else 8 if index < 75 else 16
            choices.append(f'auto {index} {step}\n')
            index += step
        n = len(choices)
        prefix = ''.join(choices) if auto else ''
        if night:
            n, tail = divmod(sources + 2, 4)
            prefix = (f'night {n} groups {tail} tail Y 13.00 12.98 25.96 delta 5.34 2.12\n'
                      'night exposure 32000 us mean\n')
        self.data = (prefix + ''.join(f'encode {i+1} {round(i*1e9/30)}\n' for i in range(n)) +
                     f'hyperlapse {sources} sources {n} encoded\n' +
                     f'{sources+9} inputs 0 projections {sources} crops 0 warps {sources} outputs \nLIVE PASS\n').encode()

    def communicate(self, timeout):
        return self.data, None


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.out = self.folder / 'clip.mp4'

    def test_controller(self):
        view, other = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with view, other:
            for seconds in range(1, 61):
                with patch('builtins.print'):
                    times = gyro.drive(Worker(seconds*30), view, seconds, None, None, 'x4')
                self.assertEqual(len(times), (seconds*30 + 3) // 4)
            for before, after in [(b'encode 2 33333333', b'encode 2 33333000'),
                                  (b'hyperlapse', b'wrong'), (b'39 inputs', b'40 inputs'),
                                  (b'encode 1 0', b'dropped')]:
                worker = Worker(30)
                worker.data = worker.data.replace(before, after)
                with self.assertRaises(ValueError):
                    gyro.drive(worker, view, 1, None, None, 'x4')

    def test_stop(self):
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        stop = threading.Event()
        with a, b:
            with self.assertRaises(ValueError):
                gyro.drive(Worker(31), a, 60, None, stop, 'x4')
            stop.set()
            self.assertEqual(len(gyro.drive(Worker(31), a, 60, None, stop, 'x4')), 8)
            self.assertEqual(b.recv(2, socket.MSG_DONTWAIT), b'S')

    def test_restrictions(self):
        with patch.object(gyro, 'hyperlapse_available', return_value=False):
            with self.assertRaises(ValueError):
                recorder.record(self.out, 1080, 4, hyperlapse='x4')
        with patch.object(gyro, 'hyperlapse_available', return_value=True), \
                patch.object(gyro, 'available', return_value=True):
            for height, camera, point in [(2160, 'main', None), (1080, 'macro', None), (1080, 'main', 1)]:
                with self.assertRaisesRegex(ValueError, 'main camera|settings'):
                    recorder.record(self.out, height, 4, hyperlapse='x4', point=point, camera=camera)
            stop = threading.Event()
            stop.set()
            self.assertIs(recorder.record(self.out, 1080, 4, hyperlapse='x4', stop=stop), False)
        self.assertFalse(list(self.folder.iterdir()))

    def test_night_selection(self):
        view, other = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        stop = threading.Event()
        stop.set()
        with view, other:
            for n in (30, 31, 32, 33, 34, 1799, 1800):
                pts = gyro.drive(Worker(n, night=True), view, 60, None, stop, 'night')
                self.assertEqual(len(pts), (n + 2) // 4)
                self.assertEqual(other.recv(1), b'S')
            for before, after in ((b'8 groups', b'9 groups'), (b'0 tail', b'3 tail'),
                                  (b'32000', b'35000'), (b'25.96', b'4.00'),
                                  (b'night exposure', b'missing'), (b'13.00', b'256.33')):
                worker = Worker(30, night=True)
                worker.data = worker.data.replace(before, after)
                with self.assertRaises(ValueError):
                    gyro.drive(worker, view, 1, None, None, 'night')
            with self.assertRaises(ValueError):
                gyro.drive(Worker(30), view, 1, None, None, 'night')

    def test_missing_night(self):
        with patch.object(gyro, 'hyperlapse_available', return_value=True), \
                patch.object(gyro, 'night_available', return_value=False):
            with self.assertRaises(ValueError):
                recorder.record(self.out, 1080, 4, hyperlapse='night')

    def test_auto_selection(self):
        view, other = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with view, other:
            for seconds, expected in ((1, 8), (4, 17), (60, 122)):
                pts = gyro.drive(Worker(seconds*30, True), view, seconds, None, None, 'auto')
                self.assertEqual(len(pts), expected)
            for before, after in ((b'auto 0 4', b'auto 1 4'), (b'auto 0 4', b'auto 0 8'),
                                  (b'auto 32 8', b'auto 32 6'), (b'auto 112 16', b''),
                                  (b'auto 80 16', b'auto 80 16\nauto 80 16'),
                                  (b'17 encoded', b'18 encoded')):
                worker = Worker(120, True)
                worker.data = worker.data.replace(before, after)
                with self.assertRaises(ValueError):
                    gyro.drive(worker, view, 4, None, None, 'auto')

    def test_missing_auto(self):
        with patch.object(gyro, 'hyperlapse_available', return_value=True), \
                patch.object(gyro, 'auto_available', return_value=False):
            with self.assertRaises(ValueError):
                recorder.record(self.out, 1080, 4, hyperlapse='auto')
            with self.assertRaises(ValueError):
                recorder.record(self.out, 1080, 4, hyperlapse='unknown')

    def test_silent_recovery(self):
        self.silent_recovery('x4', 30, ['--hyperlapse'], '4× Hyperlapse')

    def test_speed_recovery(self):
        self.silent_recovery('x32', 4, ['--speed', 'x32'], '32× Hyperlapse', '--hyperlapse=32')

    def test_other_cameras(self):
        """Every n-th picture of a running camera, 1/30 s apart in the clip"""
        source = recorder.source
        def camera(height, *args, **kwargs):
            source(height, *args, **kwargs)
            return 'videotestsrc is-live=true ! video/x-raw,format=NV12,width=1920,height=1088,framerate=30/1 ! '
        def pipeline(*args, **kwargs):
            desc = build(*args, **kwargs)
            self.assertNotIn('pulsesrc', desc)
            start, end = desc.index('v4l2h264enc'), desc.index('video/x-h264,')
            return desc[:start] + 'x264enc name=encoder tune=zerolatency speed-preset=ultrafast ! ' + desc[end:].replace('level=(string)4 ', '')
        build = recorder.pipeline
        for lens, mode, seconds, expected in ('front', 'x8', 4, 15), ('wide', 'x64', 5, 3):
            with patch.object(recorder, 'source', camera), patch.object(recorder, 'pipeline', pipeline):
                recorder.record(self.out, 1080, seconds, camera=lens, hyperlapse=mode, mirror=lens == 'front')
            stream, stats = recorder.probe(str(self.out), silent=True)
            self.assertAlmostEqual(stats[2], expected, delta=1)
            self.assertEqual(recorder.lies(stream, recorder.rotation(lens, 0, lens == 'front')), True)
            self.out.unlink()
        for wrong in dict(hyperlapse='auto'), dict(hyperlapse='x5'), dict(hyperlapse='x8', height=720):
            with self.assertRaises(ValueError):
                recorder.record(self.out, wrong.pop('height', 1080), 4, camera='front', **wrong)
        self.assertFalse(list(self.folder.iterdir()))

    def test_auto_recovery(self):
        self.silent_recovery('auto', 17, ['--auto-hyperlapse'], 'Auto Hyperlapse')

    def test_night_recovery(self):
        self.silent_recovery('night', 30, ['--night-hyperlapse'], 'Night Hyperlapse')

    def silent_recovery(self, mode, frames, flags, title, flag=None):
        flag = flag or flags[0]
        helper = self.folder / '.local/lib/a52-vdis'
        helper.mkdir(parents=True)
        (helper / 'hyperlapse-v1').write_text('4\n')
        (helper / 'hyperlapse-speeds-v1').touch()
        if mode in ('auto', 'night'):
            (helper / f'hyperlapse-{mode}-v1').touch()
        (helper / 'record.py').write_text(
            "import sys, os\nfrom pathlib import Path\n"
            f"assert sys.argv[1] == '120' and sys.argv[4:] == [{flag!r}]\n"
            "os.write(int(sys.argv[2]), Path(__file__).with_name('test.mkv').read_bytes())\n"
            f"sys.stdout.buffer.write({Worker(120, mode == 'auto', mode == 'night', int(mode[1:]) if mode[0] == 'x' else 4).data!r})\n")
        env = dict(os.environ, HOME=str(self.folder))
        command = [sys.executable, base / 'a52-record', '--seconds', '4', *flags, self.out]
        source = helper / 'test.mkv'
        sp.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=size=1920x1088:rate=30:duration=1',
                '-frames:v', str(frames), '-c:v', 'libx264', '-preset', 'ultrafast', '-threads', '1', source], check=True)
        sp.run(command, env=env, check=True)
        self.assertEqual(self.out.stat().st_mode & 0o777, 0o600)
        stream, stats = recorder.probe(str(self.out), silent=True)
        self.assertEqual((stats[2], stream['height']), (frames, 1080))
        sp.run(['ffmpeg', '-v', 'error', '-xerror', '-threads', '1', '-noautorotate',
                '-i', self.out, '-f', 'null', '-'], check=True)
        self.out.unlink()
        with patch.object(gyro, 'HELPER', helper / 'record.py'), \
                patch.object(recorder.os, 'link', side_effect=OSError('full disk')), \
                self.assertRaises(recorder.InterruptedCapture):
            recorder.record(self.out, 1080, 4, hyperlapse=mode, on_frame=lambda _: None)
        (_, raw, label), = recorder.pending(self.folder)
        self.assertEqual(label, title)
        self.assertEqual(raw.read_bytes(), source.read_bytes())
        sp.run([sys.executable, base / 'a52-record', '--recover', raw, self.out], env=env, check=True)
        self.assertFalse(raw.exists())
        self.assertEqual(recorder.probe(str(self.out), silent=True)[1], stats)
        self.out.unlink()
        sp.run(['ffmpeg', '-v', 'error', '-i', source, '-f', 'lavfi', '-i', 'anullsrc=d=1',
                '-c:v', 'copy', '-c:a', 'aac', raw], check=True)
        raw.chmod(0o600)
        with self.assertRaises(ValueError):
            recorder.recover(raw, self.out)
        self.assertTrue(raw.exists())
        self.assertFalse(self.out.exists())


if __name__ == '__main__':
    unittest.main()
