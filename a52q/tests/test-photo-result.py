#!/usr/bin/python3
"""Check GTK save behavior with no display, camera, media or sound device."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'recording'))
from a52_video import Video


class Result(unittest.TestCase):
    def finish(self, count, *, error=None, failed=0):
        saved = [Path(f'Pictures/{n}.jpg') for n in range(count)]
        app = Mock(inhibitor=0, closing=False, mode='stopping',
                   shots=SimpleNamespace(saved=saved, failed=failed))
        Video.finished(app, Path('Videos/movie.mp4'), error)
        if saved:
            app.best.saved.assert_called_once_with(saved[-1])
            app.best.set_label.assert_called_once_with('View photo')
        else:
            app.best.saved.assert_not_called()
        if error:
            app.review.saved.assert_not_called()
        else:
            app.review.saved.assert_called_once()
        return app.status.set_text.call_args.args[0]

    def test_interrupted_video(self):
        message = self.finish(1, error='Original kept')
        self.assertIn('Original kept', message)
        self.assertIn('Photo saved', message)

    def test_multiple(self):
        self.assertIn('3 photos saved', self.finish(3))

    def test_failed_last(self):
        message = self.finish(2, failed=1)
        self.assertIn('2 photos saved', message)
        self.assertIn('Photo unavailable', message)

    def test_no_photos(self):
        self.assertNotIn('photo', self.finish(0).lower())


if __name__ == '__main__':
    unittest.main()
