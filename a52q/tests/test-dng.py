#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic TIFF, no handset, calibration or media required."""
from pathlib import Path
import runpy
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

tool = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'photos/a52-dng'))


def fixture():
    d = bytearray(522)
    struct.pack_into('<2sHI', d, 0, b'II', 42, 8)

    def tags(offset, entries):
        struct.pack_into('<H', d, offset, len(entries))
        for i, entry in enumerate(entries):
            struct.pack_into('<HHII', d, offset + 2 + i * 12, *entry)

    tags(8, [(330, 13, 1, 64), (50706, 1, 4, 513)])
    tags(64, [(256, 3, 1, 4), (257, 3, 1, 2), (258, 3, 1, 10),
              (259, 3, 1, 1), (262, 3, 1, 32803), (273, 4, 1, 512),
              (277, 3, 1, 1), (279, 4, 1, 10), (33421, 3, 2, 0x20002),
              (33422, 1, 4, 0x01020001), (50714, 5, 4, 300), (50717, 4, 1, 1023)])
    struct.pack_into('<8I', d, 300, *((0, 1) * 4))
    d[512:] = bytes(range(10))
    return d


class TestDNG(unittest.TestCase):
    def test_metered(self):
        data = fixture()
        struct.pack_into('<H', data, 8, 3)
        struct.pack_into('<HHII', data, 34, 34665, 13, 1, 350)
        struct.pack_into('<HHHII', data, 350, 1, 33434, 5, 1, 400)
        struct.pack_into('<II', data, 400, 1, 10)
        with self.assertRaisesRegex(ValueError, 'black levels'):
            tool['check_frame'](data, 4, 2, 'GRBG', None, 100000)
        struct.pack_into('<8I', data, 300, *((64, 1) * 4))
        with self.assertRaisesRegex(ValueError, 'EXIF'):
            tool['check_frame'](data, 4, 2, 'GRBG', None, 95000)
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp) / 'runtime'
            (runtime / 'ipa').mkdir(parents=True)
            out = Path(tmp) / 'shot.dng'

            def shoot(args, cwd, **kw):
                self.assertEqual(kw['env']['LIBCAMERA_CAMSS_NATIVE_RAW'], '1')
                self.assertEqual(kw['env']['LD_LIBRARY_PATH'], str(runtime))
                (Path(cwd) / 'frame.dng').write_bytes(data)
                return subprocess.CompletedProcess(args, 0, 'ExposureTime = 100001',
                    '3A converged after 12 warm-up frames\nNative RAW 4x2 exposure')

            with patch.dict(tool['capture'].__globals__, RUNTIME=runtime,
                            MODES={'main': ('test', '1', '2', 4, 2, 'GRBG')}), \
                    patch('subprocess.run', side_effect=shoot):
                with self.assertRaisesRegex(ValueError, 'incomplete metering'):
                    tool['capture']('main', out)
                for name in ('libcamera.so.0.7', 'libcamera-base.so.0.7', 'camss_ipa_proxy',
                             'ipa/ipa_camss.so', 'ipa/ipa_camss.so.sign'):
                    (runtime / name).touch()
                tool['capture']('main', out)
                self.assertEqual(out.read_bytes(), data)
                out.unlink()
                struct.pack_into('<II', data, 400, 1, 0)
                with self.assertRaisesRegex(ValueError, 'EXIF'):
                    tool['capture']('main', out)
                self.assertFalse(out.exists())

    def test_correct_once(self):
        data = fixture()
        tool['check_frame'](data, 4, 2, 'GRBG', 17)
        tool['check_frame'](data, 4, 2, 'GRBG', 23)
        expected = fixture()
        struct.pack_into('<8I', expected, 300, *((17, 1) * 4))
        self.assertEqual(data, expected)

    def test_bad_output(self):
        for d, w, order in [(fixture()[:-1], 4, 'GRBG'), (fixture(), 8, 'GRBG'),
                            (fixture(), 4, 'RGGB'), (fixture()[:-5]+bytes(5), 4, 'GRBG')]:
            with self.assertRaises(ValueError):
                tool['check_frame'](d, w, 2, order, 17)

    def test_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / 'test.yaml'
            profile.write_text('   blackLevel: 1088\n')
            self.assertEqual(tool['profile_black'](profile), 17)
            profile.write_text(profile.read_text()*2)
            with self.assertRaises(ValueError):
                tool['profile_black'](profile)

    def test_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'photo #1.dng'

            def shoot(args, cwd, **kw):
                self.assertIn('--strict-formats', args)
                self.assertIn('--file=frame.dng', args)
                self.assertEqual(kw['env']['LIBCAMERA_PIPELINES_MATCH_LIST'], 'simple')
                (Path(cwd) / 'frame.dng').write_bytes(fixture())

            with patch.dict(tool['capture'].__globals__, profile_black=lambda _: 17,
                            MODES={'main': ('test', '1', '2', 4, 2, 'GRBG')}), \
                    patch('subprocess.run', side_effect=shoot) as cam:
                tool['capture']('main', out)
                self.assertEqual(out.stat().st_mode & 0o777, 0o600)
                with self.assertRaises(FileExistsError):
                    tool['capture']('main', out)
                cam.assert_called_once()
                out.unlink()

                def race(*args, **kw):
                    shoot(*args, **kw)
                    out.write_bytes(b'other writer')

                cam.side_effect = race
                with self.assertRaises(FileExistsError):
                    tool['capture']('main', out)
                self.assertEqual(out.read_bytes(), b'other writer')
                self.assertEqual(list(Path(tmp).iterdir()), [out])


if __name__ == '__main__':
    unittest.main()
