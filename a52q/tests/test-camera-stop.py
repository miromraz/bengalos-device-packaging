#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Camera startup cancellation. All GStreamer pipelines use synthetic video."""
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'recording'))
import gst_run
import recorder


class Stop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.output = self.directory / 'test.mp4'
        self.sink = self.directory / 'opened'
        self.pipe = ('videotestsrc is-live=true ! video/x-raw,width=32,height=32,framerate=30/1'
                     ' ! filesink location=' + str(self.sink))
        self.stop = threading.Event()

    def test_before_start(self):
        self.stop.set()
        result = gst_run.run(self.pipe, 1, stop=self.stop)
        self.assertFalse(self.sink.exists(), 'opened output after losing focus')
        self.assertIs(result, False)

    def test_after_parse(self):
        real_viewer = gst_run.viewer
        def cancel(*args):
            result = real_viewer(*args)
            self.stop.set()
            return result
        with patch.object(gst_run, 'viewer', cancel):
            result = gst_run.run(self.pipe + ' videotestsrc is-live=true ! appsink name=view wait-on-eos=false', 1,
                                 stop=self.stop, on_frame=self.fail)
        self.assertFalse(self.sink.exists(), 'entered PLAYING despite cancellation during setup')
        self.assertIs(result, False)

    def test_record_pending(self):
        def cancel(*args, **kwargs):
            self.stop.set()
            return self.pipe
        with patch.object(recorder, 'pipeline', cancel), patch.object(recorder, 'publish') as publish:
            result = recorder.record(self.output, 1080, 1, stop=self.stop)
            self.assertFalse(self.sink.exists())
            publish.assert_not_called()
            self.assertIs(result, False)
            self.assertEqual(list(self.directory.iterdir()), [])

    def test_length(self):
        """Without a length a clip may fill the storage, up to twice its size and a reserve."""
        given = []

        def run(_pipe, seconds, **_):
            given.append(seconds)
            return False

        room = shutil.disk_usage(self.directory)
        with patch.object(gst_run, 'run', run), patch.object(shutil, 'disk_usage') as disk:
            for free, height, seconds in (10**10, 1080, 1988), (10**10, 2160, 618), (10**11, 'full', 16656):
                disk.return_value = room._replace(free=free)
                self.assertIs(recorder.record(self.output, height, stop=self.stop), False)
                self.assertEqual(given.pop(), seconds + 5)
            disk.return_value = room._replace(free=10**8)
            with self.assertRaisesRegex(OSError, 'Insufficient space'):
                recorder.record(self.output, 1080, stop=self.stop)
        with self.assertRaisesRegex(ValueError, '1 to 60'):
            recorder.record(self.output, 1080)      # nothing could end it

    def test_shutter_immediately_before_stop(self):
        results = []
        shots = recorder.VideoPhotos(1080, 'main', self.directory, results.append)
        desc = recorder.pipeline(1080, live=True, photos=True)
        branches = desc[desc.index('tee name='):desc.index('v4l2h264enc')]
        stream = ('videotestsrc is-live=true ! video/x-raw,format=NV12,width=1920,'
                  'height=1088,framerate=30/1 ! ' + branches + 'fakesink sync=false')

        def click_and_stop(_frame):
            self.assertTrue(shots.request())
            self.assertFalse(shots.request())
            self.stop.set()

        def after_eos(_pipe, _bind):
            self.assertTrue(shots.closed)
            self.assertFalse(shots.requested.is_set())
            self.assertFalse(shots.request())

        gst_run.run(stream, 3, stop=self.stop, on_frame=click_and_stop, shots=shots, after_eos=after_eos)
        shots.finish()
        self.assertTrue(self.stop.is_set())
        self.assertEqual(len(results), 1)
        self.assertIsNotNone(results[0], 'accepted photo was lost at stop')
        self.assertEqual(results, shots.saved)
        self.assertTrue(results[0].read_bytes().startswith(b'\xff\xd8'))
        self.assertFalse(shots.request())

    def test_active_stop(self):
        frames = []
        def frame(data):
            frames.append(data)
            self.stop.set()
        desc = ('videotestsrc is-live=true ! video/x-raw,format=RGB,width=32,height=32 '
                '! appsink name=view max-buffers=1 drop=true wait-on-eos=false')
        ended = []
        result = gst_run.run(desc, 2, stop=self.stop, on_frame=frame,
                             frame_bytes=32*32*3, after_eos=lambda *_: ended.append(True))
        self.assertIsNot(result, False)
        self.assertEqual(len(frames), 1)
        self.assertEqual(ended, [True])


if __name__ == '__main__':
    unittest.main()
