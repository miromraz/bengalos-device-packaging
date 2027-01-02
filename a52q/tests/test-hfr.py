#!/usr/bin/env python3
"""Run under a private Xvfb display. No camera, microphone or Venus required."""
import os
from pathlib import Path
import re
import runpy
import socket
import subprocess as sp
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / 'recording'
sys.path.insert(0, str(SRC))
import hfr
import recorder
from a52_video import Video, GLib

hardware = hfr.pipeline


def synthetic(*args):
    desc = hardware(*args)
    assert 'output-io-mode=dmabuf-import' in desc
    assert ('pulsesrc' in desc) == (args[1] == 60)
    desc = desc.replace('libcamerasrc camera-name="' + recorder.MAIN + '"',
                        'videotestsrc is-live=true pattern=black')
    desc = desc.replace('pulsesrc', 'audiotestsrc is-live=true')
    return re.sub(r'v4l2h264enc.*?video/x-h264,level=\(string\)[0-9.]+',
                  'x264enc tune=zerolatency speed-preset=ultrafast threads=2 key-int-max=30',
                  desc, flags=re.S)


class HighSpeed(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.clip = self.root / 'clip.mp4'
        self.enterContext(patch.object(hfr, 'PARAMS', self.root))
        (self.root / 'titan170_pix_direct').write_text('Y\n')
        (self.root / 'titan170_dual_ife').write_text('N\n')
        probe = sp.check_output

        def camera_info(cmd, **kwargs):
            if cmd[0] != 'cam':
                return probe(cmd, **kwargs)
            fps = int(kwargs['env']['LIBCAMERA_CAMSS_HFR'])
            width, padded = (1920, 1088) if fps == 60 else (1280, 736)
            front = kwargs['env'].get('LIBCAMERA_CAMSS_CAMERAS') == 'front'
            camera = '/base/soc@0/' + recorder.CAMERAS['front'][1] if front else recorder.MAIN
            self.assertEqual(cmd, ['cam', '-c', camera, '-s',
                                   f'role=video,width={width},height={padded},pixelformat=NV12',
                                   '--strict-formats', '--info'])
            return self.formats[fps]

        self.formats = {60: '  - 1440x810\n  - 1920x1088\n', 240: '  - 1280x720\n  - 1280x736\n'}
        self.formats[120] = self.formats[240]
        self.enterContext(patch.object(sp, 'check_output', camera_info))
        self.enterContext(patch.object(hfr, 'pipeline', synthetic))

    def test_route(self):
        for fps in (60, 240):
            self.assertTrue(hfr.available(fps, recorder.MAIN))
        self.formats = dict.fromkeys((60, 240), '  - 1920x1088\n')
        for fps in (60, 240):
            self.assertFalse(hfr.available(fps, recorder.MAIN))
        with self.assertRaisesRegex(ValueError, 'unavailable'):
            recorder.record(self.clip, 1080, 1, fps=60)
        with patch.object(hfr, 'PARAMS', self.root / 'missing'):
            self.assertFalse(hfr.available(60, recorder.MAIN))

    def test_front(self):
        front = '/base/soc@0/' + recorder.CAMERAS['front'][1]
        self.assertTrue(hfr.available(120, front))
        self.assertFalse(hfr.available(120, recorder.MAIN))
        with patch.object(sys, 'argv', ['a52-record', '--fps', '120', '--camera', 'front', str(self.clip)]), \
                patch('signal.signal'), patch.object(recorder, 'record') as record:
            runpy.run_path(str(SRC / 'a52-record'), run_name='__main__')
            self.assertEqual(record.call_args.args, (self.clip, 720, 10))
            self.assertEqual(record.call_args.kwargs['camera'], 'front')
            self.assertEqual(record.call_args.kwargs['fps'], 120)
        self.formats[120] += '  - 1920x1088\n'
        self.assertFalse(hfr.available(120, front))

    def test_cli(self):
        self.enterContext(patch('signal.signal'))
        for fps, height in ((60, 1080), (240, 720)):
            with patch.object(sys, 'argv', ['a52-record', '--fps', str(fps), str(self.clip)]), \
                    patch.object(recorder, 'record') as record:
                runpy.run_path(str(SRC / 'a52-record'), run_name='__main__')
                self.assertEqual(record.call_args.args, (self.clip, height, 10))
                self.assertEqual(record.call_args.kwargs['fps'], fps)
        for args in (['--camera', 'wide'], ['--height', '1080'], ['--stabilize']):
            with patch.object(sys, 'argv', ['a52-record', '--fps', '240', *args, str(self.clip)]), \
                    self.assertRaises(SystemExit) as exc:
                runpy.run_path(str(SRC / 'a52-record'), run_name='__main__')
            self.assertEqual(exc.exception.code, 2)

    def test_clips(self):
        for fps, height in ((60, 1080), (240, 720)):
            frames = []
            recorder.record(self.clip, height, 5, fps=fps, on_frame=lambda frame: frames.append(len(frame)))
            self.assertGreater(len(frames), 5)
            self.assertEqual(set(frames), {144 * 256 * 3})
            stream, video, *sound = recorder.probe(str(self.clip), fps=fps)
            self.assertEqual(video[2], 5 * fps)
            self.assertEqual(video[1], 5 if fps == 60 else 40)
            self.assertEqual(bool(sound), fps == 60)
            self.assertEqual(self.clip.stat().st_mode & 0o777, 0o600)
            sp.run(['ffmpeg', '-xerror', '-v', 'error', '-threads', '2', '-noautorotate',
                    '-i', self.clip, '-f', 'null', '-'], check=True)
            self.clip.unlink()

    def test_delayed_encoder(self):
        # Hold the first picture behind audio by >32 ms. At 1 µs Matroska
        # ticks this reproduced signed block offset wrap on interleaving.
        with patch.object(hfr, 'pipeline', lambda *a: synthetic(*a).replace(
                'x264enc', 'queue ! identity sleep-time=24000 ! x264enc')):
            recorder.record(self.clip, 1080, 1, fps=60)
        _, video, audio = recorder.probe(str(self.clip), fps=60)
        self.assertEqual(video[2], 60)
        self.assertLessEqual(abs(video[1]-audio[1]), .05)

    def test_lead_in(self):
        # A picture lost while the encoder starts is cut off, a later one is an error.
        self.assertTrue(all(n % 30 == 0 for n in hfr.LEAD.values()))
        for fps, gap, good in ((240, 40, True), (240, 90, True), (240, 91, False), (60, 1, False)):
            total = 30 + hfr.LEAD[fps]
            lines = ''.join(f'<seq> chain pts: 0:00:{i/fps:.9f}, x offset: {i + (i >= gap)}, \\n' for i in range(total))
            view, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            with view, peer, sp.Popen([sys.executable, '-c', f'import sys; sys.stderr.write("{lines}")'],
                                      stderr=sp.PIPE) as child:
                if good:
                    stamps = hfr.drive(child, view, fps, 30, 1, None, None)
                    self.assertEqual(len(stamps), 30)
                    self.assertAlmostEqual(stamps[0], hfr.LEAD[fps] / fps)
                else:
                    with self.assertRaisesRegex(ValueError, 'lost pictures'):
                        hfr.drive(child, view, fps, 30, 1, None, None)

    def test_rate_drift(self):
        for rate in ('604/10', '596/10'):
            with patch.object(hfr, 'pipeline', lambda *a: synthetic(*a).replace(
                    'framerate=60/1', 'framerate=' + rate)):
                recorder.record(self.clip, 1080, 2, fps=60)
            _, video, audio = recorder.probe(str(self.clip), fps=60)
            self.assertEqual(video[2], 120)
            self.assertLessEqual(abs(video[1]-audio[1]), .005)
            self.clip.unlink()

    def test_stop(self):
        for fps, height in ((60, 1080), (240, 720)):
            for delay in (0, .05, .85):
                event = threading.Event()
                timer = threading.Timer(delay, event.set)
                timer.start()
                try:
                    result = recorder.record(self.clip, height, 5, fps=fps, stop=event)
                finally:
                    timer.cancel()
                    timer.join()
                if delay < .1:
                    self.assertIs(result, False)
                    self.assertFalse(self.clip.exists())
                else:
                    _, video, *_ = recorder.probe(str(self.clip), fps=fps)
                    self.assertTrue(.3*fps <= video[2] < fps*2)
                    self.clip.unlink()
                self.assertFalse(list(self.root.glob('*.mkv')))

    def test_failures(self):
        with patch.object(recorder.shutil, 'disk_usage') as disk:
            disk.return_value.free = 111_999_999
            with self.assertRaisesRegex(OSError, 'space'):
                recorder.record(self.clip, 1080, 5, fps=60)
        for replacement, message in (
                ('identity error-after=12 ! x264enc', 'failed'),
                ('videorate drop-only=true ! video/x-raw,framerate=120/1 ! x264enc', 'lost pictures')):
            with patch.object(hfr, 'pipeline', lambda *a: synthetic(*a).replace('x264enc', replacement)), \
                    self.assertRaisesRegex((ValueError, RuntimeError), message):
                recorder.record(self.clip, 720, 1, fps=240)
            self.assertFalse(self.clip.exists())
            self.assertFalse(list(self.root.glob('*.mkv')))
        with patch.object(hfr, 'pipeline', lambda *a: synthetic(*a).replace('location=capture.mkv',
                                                                           'location=/dev/full')), \
                self.assertRaisesRegex(RuntimeError, 'failed'):
            recorder.record(self.clip, 720, 1, fps=240)
        self.assertFalse(self.clip.exists())
        self.assertFalse(list(self.root.glob('*.mkv')))

    def test_recovery(self):
        with patch.object(recorder, 'finish_hfr', side_effect=OSError(28, 'No space left')), \
                self.assertRaises(recorder.InterruptedCapture):
            recorder.record(self.clip, 720, 1, fps=240)
        self.assertFalse(self.clip.exists())
        (_, raw, _), = recorder.pending(self.root)
        recorder.recover(raw, self.clip)
        self.assertFalse(raw.exists())
        _, video = recorder.probe(str(self.clip), fps=240)
        self.assertEqual(video[2], 240)

    def test_delayed_camera(self):
        with patch.object(hfr, 'pipeline', lambda *a: synthetic(*a).replace(
                'videotestsrc', 'videotestsrc timestamp-offset=100000000')):
            recorder.record(self.clip, 1080, 1, fps=60)
        _, video, audio = recorder.probe(str(self.clip), fps=60)
        self.assertEqual(video[2], 60)
        self.assertLessEqual(abs(audio[0]), .025)
        self.assertLessEqual(abs(video[1]-audio[1]), .05)

    def test_missing_sound(self):
        """Sound that is lost 0.4 s before the end: silence there, and the clip is kept."""
        with patch.object(hfr, 'pipeline', lambda *a: synthetic(*a).replace('audiotestsrc', 'audiotestsrc num-buffers=30')):
            recorder.record(self.clip, 1080, 1, fps=60)
        _, video, audio = recorder.probe(str(self.clip), fps=60)
        self.assertEqual(video[2], 60)
        self.assertLessEqual(abs(audio[0]), .025)
        self.assertLessEqual(abs(video[1]-audio[1]), .05)
        sound = memoryview(sp.run(['ffmpeg', '-v', 'error', '-i', self.clip, '-ac', '1', '-ar', '1000', '-f', 's16le', '-'],
                                  check=True, capture_output=True).stdout).cast('h')
        self.assertGreater(max(map(abs, sound[100:400])), 1000)
        self.assertLess(max(map(abs, sound[800:])), 50)

    @unittest.skipUnless(os.getenv('A52_LONG_TEST'), 'set A52_LONG_TEST=1 for full-minute fixtures')
    def test_minute(self):
        def untimed(*args):
            desc = synthetic(*args).replace('is-live=true', 'is-live=false')
            return desc.replace('audiotestsrc ', 'audiotestsrc num-buffers=2830 ').replace(
                'framerate=60/1', 'framerate=6006/100')

        self.enterContext(patch.object(hfr, 'pipeline', untimed))
        self.enterContext(patch.object(recorder.shutil, 'disk_usage')).return_value.free = 600_000_000
        for fps, height in ((60, 1080), (240, 720)):
            recorder.record(self.clip, height, 60, fps=fps)
            _, video, *sound = recorder.probe(str(self.clip), fps=fps)
            self.assertEqual(video[2], fps*60)
            self.assertEqual(video[1], 60 if fps == 60 else 480)
            if fps == 60:
                self.assertLess(abs(sound[0][1] - video[1]), .01)
            self.clip.unlink()

    def test_bad_stamps(self):
        pts = [i/60 for i in range(60)]
        for index, value in ((10, .25), (11, .185), (59, 1)):
            damaged = pts.copy()
            damaged[index] = value
            with self.assertRaises(ValueError):
                hfr.check_times(60, pts, None, damaged, False)

    def test_gtk(self):
        def wait(predicate):
            end = time.monotonic() + 10
            while not predicate():
                if time.monotonic() >= end:
                    self.fail((app.mode, app.status.get_text()))
                GLib.MainContext.default().iteration(False)
                time.sleep(.005)

        self.enterContext(patch.object(recorder.gyro_record, 'available', return_value=False))
        self.enterContext(patch.object(recorder, 'source', return_value=(
            'videotestsrc is-live=true pattern=black ! video/x-raw,width=640,height=360,framerate=30/1 ! ')))
        self.enterContext(patch.object(recorder.shutil, 'disk_usage')).return_value.free = 600_000_000
        app = Video()
        app.video_folder = lambda: self.root
        app.register(None)
        app.activate()
        self.assertEqual(app.fast_modes, {2: 60, 3: 240})
        for index, fps in app.fast_modes.items():
            app.resolution.set_selected(index)
            self.assertFalse(app.gyro or app.camera.get_sensitive() or app.take.get_sensitive())
            self.assertFalse(app.balance.get_sensitive())
            app.button.emit('clicked')
            wait(lambda: app.mode == 'preview' and app.button.get_sensitive())
            app.button.emit('clicked')
            wait(lambda: app.mode == 'recording' and app.first and time.monotonic()-app.first > .6)
            self.assertFalse(app.shutter.get_visible())
            self.assertIn('Stereo' if fps == 60 else 'Silent', app.status.get_text())
            if fps == 60:
                app.button.emit('clicked')
            else:
                app.hidden()
            wait(lambda: app.mode == 'idle')
            self.assertIsNotNone(app.last_clip, app.status.get_text())
            self.assertTrue(app.last_clip.exists(), app.status.get_text())
            recorder.probe(str(app.last_clip), fps=fps)
            app.last_clip.unlink()
        app.resolution.set_selected(0)
        self.assertTrue(app.camera.get_sensitive() and app.take.get_sensitive())
        app.camera.set_selected(tuple(recorder.CAMERAS).index('front'))
        self.assertEqual(app.fast_modes, {1: 60, 2: 120})
        app.resolution.set_selected(2)
        self.assertIn('4× slower', app.fast_label)
        app.window.close()


if __name__ == '__main__':
    unittest.main(verbosity=2)
