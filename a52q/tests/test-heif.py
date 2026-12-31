#!/usr/bin/env python3
"""HEIF pictures: the file around them, with x265 in place of the chip's encoder, read back through GdkPixbuf"""
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'photos'))
import gi
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import GdkPixbuf
import heif

SOFTWARE = ('videoconvert', '!', 'x265enc', 'speed-preset=ultrafast', 'key-int-max=1', 'option-string=qp=20')
tool = runpy.run_path(str(HERE.parent / 'photos/a52-photo'))


def picture(w, h):
    """Dark to bright from left to right, blue at the top and red at the bottom"""
    y = bytes(40 + 160 * x // w for x in range(w)) * h
    return y + b''.join(bytes((160 - 64 * row // (h // 2), 96 + 64 * row // (h // 2))) * (w // 2) for row in range(h // 2))


class Heif(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)

    def test_squares(self):
        w, h = 1156, 868
        data = b''.join(heif.squares(picture(w, h), w, h))
        self.assertEqual(len(data), 3 * 2 * 512 * 512 * 3 // 2)
        third = data[2 * 512 * 768:][:512]
        self.assertEqual(third, picture(w, h)[1024:w] + picture(w, h)[w - 1:w] * (512 - (w - 1024)))

    @unittest.skipIf(subprocess.run(['gst-inspect-1.0', 'x265enc'], capture_output=True).returncode, 'no x265')
    def test_publish(self):
        w, h = 1156, 868
        with patch.object(heif, 'ENCODER', SOFTWARE):
            for zoom, to, size in (1, None, (868, 1156)), (2, None, (868, 1156)), (1, (868, 868), (868, 868)):
                (self.folder / 'still.bin').write_bytes(picture(w, h))
                with tempfile.TemporaryDirectory(dir=self.folder) as stage, tempfile.TemporaryDirectory(dir=self.folder) as out:
                    path = Path(out) / 'a.heic'
                    self.assertEqual(tool['publish'](self.folder, stage, path, 'main', w, h, 6, 10000, 100, None, None, None, zoom=zoom, to=to), path)
                    seen = GdkPixbuf.Pixbuf.new_from_file(str(path))
                self.assertEqual((seen.get_width(), seen.get_height()), size)
                # The sensor's left is the top of an upright picture, its top the right.
                line, n, data = seen.get_rowstride(), seen.get_n_channels(), seen.get_pixels()
                pixel = lambda x, y: data[int(y * size[1]) * line + int(x * size[0]) * n:][:3]
                self.assertLess(sum(pixel(.5, .1)) + 100, sum(pixel(.5, .9)))
                self.assertGreater(pixel(.95, .5)[2], pixel(.05, .5)[2] + 20)
                self.assertGreater(pixel(.05, .5)[0], pixel(.95, .5)[0] + 20)

    def test_fallback(self):
        """Without the encoder the photo is a JPEG."""
        (self.folder / 'still.bin').write_bytes(picture(320, 240))
        with tempfile.TemporaryDirectory(dir=self.folder) as stage, patch.object(heif, 'ENCODER', ('no-such-element',)):
            path = tool['publish'](self.folder, stage, self.folder / 'a.heic', 'main', 320, 240, 6, 10000, 100, None, None, None)
        self.assertEqual(path, self.folder / 'a.jpg')
        self.assertEqual(path.read_bytes()[:2], b'\xff\xd8')


if __name__ == '__main__':
    unittest.main()
