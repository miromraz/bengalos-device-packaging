#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check Pro tone on synthetic RGB, full-range NV12 and encoded photos."""
from pathlib import Path
import runpy
import sys
import tempfile
import unittest

from PIL import Image

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / name) for name in ('photos', 'recording')]
import pro

tool = runpy.run_path(str(root / 'photos/a52-photo'))


class ToneTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.folder / 'still.bin'

    def test_curves(self):
        identity = bytes(range(256))
        self.assertEqual(pro.Tone().tables, (identity, identity))
        for key in pro.TONE_FIELDS:
            for n in range(-10, 11):
                tone = pro.Tone(**{key: n})
                self.assertEqual(tone.options(), ['--' + key, str(n)] if n else [])
                y, uv = tone.tables
                self.assertEqual((y[0], y[-1]), (0, 255))
                self.assertEqual(sorted(y), list(y))
                self.assertEqual(sorted(uv), list(uv))
                if key in ('tint', 'saturation'):
                    self.assertEqual(y, identity)
                    if key == 'tint':
                        self.assertEqual(uv[128], 128 + 2 * n)
                    else:
                        self.assertEqual((uv[88], uv[128], uv[168]), (88-4*n, 128, 168+4*n))
                    continue
                self.assertEqual(uv, identity)
                if key == 'shadows':
                    self.assertEqual(y[128:], identity[128:])
                    self.assertEqual(y[64] > 64, n > 0)
                elif key == 'highlights':
                    self.assertEqual(y[:128], identity[:128])
                    self.assertEqual(y[191] > 191, n > 0)
                else:
                    self.assertEqual((y[64] < 64, y[191] > 191), (n > 0, n > 0))
        for c in (-10, 10):
            for h in (-10, 10):
                for s in (-10, 10):
                    y, _ = pro.Tone(c, h, s).tables
                    self.assertEqual(sorted(y), list(y))

    def test_reject(self):
        for v in (-11, 11, 0.1, True):
            with self.assertRaises(ValueError):
                pro.Tone(tint=v)
        for mode in ('photo', 'native', 'night', 'hdr'):
            with self.assertRaisesRegex(ValueError, 'Tone controls'):
                tool['capture']('main', self.folder / 'new.jpg', mode=mode, tone={'contrast': 0})
        self.path.write_bytes(b'abc')
        for w, h in ((1, 2), (0, 2), (2, 2)):
            with self.assertRaises(ValueError):
                pro.Tone(tint=1).apply_nv12(self.path, w, h)
            with self.assertRaises(ValueError):
                pro.Tone(tint=1).preview(b'abc', w, h)
        self.assertEqual(self.path.read_bytes(), b'abc')

    def test_blocks(self):
        w, h = 2048, 1026
        plane = bytes(range(256)) * (w * h // 256)
        raw = plane + plane[::2]
        self.path.write_bytes(raw)
        pro.Tone().apply_nv12(self.path, w, h)
        self.assertEqual(self.path.read_bytes(), raw)
        tone = pro.Tone(-3, 10, -5, 6, 8)
        y, uv = tone.tables
        tone.apply_nv12(self.path, w, h)
        self.assertEqual(self.path.read_bytes(), plane.translate(y) + plane[::2].translate(uv))

    def test_preview_and_jpeg(self):
        w, h = 320, 240
        for light in (64, 191):
            rgb = bytes([light]) * (w * h * 3)
            self.assertIs(pro.Tone().preview(rgb, w, h), rgb)
            for sign in (-1, 1):
                tone = pro.Tone(2, 8, -4, -10, 6 * sign)
                preview = tone.preview(rgb, w, h)
                self.path.write_bytes(bytes([light]) * (w*h) + bytes([90, 150]) * (w*h//4))
                tone.apply_nv12(self.path, w, h)
                out = self.folder / f'{light}-{sign}.jpg'
                tool['develop'](self.folder, w, h, out, tool['exif'](6, 10000, 400))
                with Image.open(out) as image:
                    self.assertEqual(image.getexif()[274], 6)
                    self.assertEqual(image.getexif().get_ifd(34665)[34855], 400)
                    for a, b in zip(preview[:3], image.getpixel((40, 40))):
                        self.assertLessEqual(abs(a - b), 3)
                (self.folder / 'frame.jpg').unlink()


if __name__ == '__main__':
    unittest.main()
