#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Use synthetic frames, the real FFmpeg encoder and Pillow's independent decoder."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageOps

tool = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'photos/a52-photo'))
capture = tool['capture']
CAMERAS = {k: (v[0], v[1], 320, 240, v[4]) for k, v in tool['CAMERAS'].items()}


class Photo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.target = self.root / 'image #1.JPG'
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.root)))
        self.enterContext(patch.dict(capture.__globals__, CAMERAS=CAMERAS))

    @staticmethod
    def synth(folder, camera):
        (folder / 'still.bin').write_bytes(bytes(range(240)) * 320 + bytes([128]) * 38400)
        return 80001

    def test_round_trip(self):
        with patch.dict(capture.__globals__, acquire=self.synth):
            for camera, landscape, orientation in [('main', False, 6), ('front', False, 8),
                                                    ('main', True, 1)]:
                capture(camera, self.target, landscape)
                self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)
                with Image.open(self.target) as jpg:
                    self.assertEqual(jpg.size, (320, 240))
                    exif = jpg.getexif()
                    self.assertEqual(set(exif), {274, 34665})
                    self.assertEqual(exif[274], orientation)
                    self.assertAlmostEqual(float(exif.get_ifd(34665)[33434]), 0.080001)
                    self.assertEqual(ImageOps.exif_transpose(jpg).size,
                                     (320, 240) if landscape else (240, 320))
                self.target.unlink()
                self.assertEqual(list(self.root.iterdir()), [])

    def test_refusals(self):
        with self.assertRaises(ValueError):
            capture('main', self.root / 'raw.bin')
        with self.assertRaises(ValueError):
            tool['exif'](6, 0)
        with patch.dict(capture.__globals__, RUNTIME=self.root):
            with self.assertRaisesRegex(ValueError, 'runtime'):
                capture('main', self.target)
        def short(folder, camera):
            (folder / 'still.bin').write_bytes(b'x')
            return 50000
        with patch.dict(capture.__globals__, acquire=short):
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                capture('main', self.target)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_race(self):
        def collision(folder, camera):
            self.target.write_bytes(b'owner')
            return self.synth(folder, camera)
        with patch.dict(capture.__globals__, acquire=collision):
            with self.assertRaises(FileExistsError):
                capture('main', self.target)
            with self.assertRaises(FileExistsError):
                capture('main', self.target)
        self.assertEqual(self.target.read_bytes(), b'owner')
        self.assertEqual(list(self.root.iterdir()), [self.target])

    def test_reject_binned(self):
        for file in ('libcamera.so.0.7', 'libcamera-base.so.0.7', 'ipa/ipa_camss.so',
                     'ipa/ipa_camss.so.sign', 'camss_ipa_proxy', 'tools/cameras/cams4/still.py'):
            (self.root / file).parent.mkdir(exist_ok=True, parents=True)
            (self.root / file).touch()
        shot = subprocess.CompletedProcess([], 0, 'ExposureTime = 50000', 'Native RAW 160x120 ')
        with patch.dict(capture.__globals__, RUNTIME=self.root), \
                patch('subprocess.run', return_value=shot) as cam:
            with self.assertRaisesRegex(ValueError, 'native'):
                capture('front', self.target)
            self.assertEqual(cam.call_args.kwargs['env']['LIBCAMERA_CAMSS_FULL_SIZE'], 'native')
            self.assertIn('--strict-formats', cam.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
