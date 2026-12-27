#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic calibration, negative evidence checks and a JPEG round trip."""
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / name) for name in ('photos', 'recording')]
import pro

tool = runpy.run_path(str(root / 'photos/a52-photo'))
capture = tool['capture']
META = '''ExposureTime = 9999
ExposureTimeMode = 1
AnalogueGainMode = 1
AnalogueGain = 14.0
DigitalGain = 1.0
AwbEnable = false
'''
LOG = '''Lens to 255 in frame 1
Lens to 300 in frame 2
3A converged after 12 warm-up frames
ICP still: gain 14 lux 310 cct 6400 wb 1.5 1 1.8
'''


class Manual(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.profile = self.work / 'fixture.json'
        self.profile.write_text('{"sensor":"s5kgw1p","gain100":3.5,"far":250,"near":750}')
        self.enterContext(patch.object(pro, 'PROFILE', self.profile))
        self.enterContext(patch.object(pro, 'presets', return_value=[(6500, 1.5, 1.8)]))
        self.shot = pro.Shot(100, 400, 1, 6500)

    def test_controls(self):
        for speed in pro.SPEEDS:
            for iso in pro.ISO:
                for pos in pro.FOCUS:
                    s = pro.Shot(speed, iso, pos)
                    self.assertIn(f'ExposureTime: {round(1e6/speed)}\n', s.script())
                    self.assertIn(f'analogue-gain={iso*.035:.6f}', s.preview())
                    self.assertEqual('lens-position' in s.preview(), pos is not None)
                    self.assertEqual('AfMode: 0' in s.script(), pos is not None)
                    self.assertNotIn('ColourGains', s.script())
        self.assertIn('AwbEnable: false', self.shot.script())
        self.assertIn('awb-enable=false', self.shot.preview())

    def test_invalid(self):
        for args in [(32, 100), (100, 900), (100, 100, -1), (100, 100, None, 5000)]:
            with self.assertRaises(ValueError):
                pro.Shot(*args)
        for data in ('{}', 'null', '[]', self.profile.read_text().replace('250', '800')):
            self.profile.write_text(data)
            with self.assertRaises(ValueError):
                pro.Shot(100, 400)
        for kwargs in (dict(mode='native', shutter=50), dict(mode='pro'), dict(mode='hdr', iso=50)):
            with self.assertRaises(ValueError):
                capture('main', self.work / 'out.jpg', **kwargs)

    def test_confirmation(self):
        self.shot.confirm(9999, META, LOG)
        for meta in (META + META, META.replace('= 1\n', '= 0\n'), META.replace('false', 'true'),
                     META.replace('14.0', '13.5'), META.replace('1.0', '1.5'), ''):
            with self.assertRaises(ValueError):
                self.shot.confirm(9999, meta, LOG)
        for log in (LOG + LOG, LOG + 'Lens to 255 in frame 3', LOG.replace('300', '301'),
                    LOG.replace('14 lux', '12 lux'), LOG.replace('1.8', '1.9'),
                    LOG + 'ERROR', LOG + 'Photo type 0x055', ''):
            with self.assertRaises(ValueError):
                self.shot.confirm(9999, META, log)
        with self.assertRaises(ValueError):
            self.shot.confirm(9800, META, LOG)

    def test_capture(self):
        for name in ('libcamera.so.0.7', 'libcamera-base.so.0.7', 'ipa/ipa_camss.so',
                     'ipa/ipa_camss.so.sign', 'camss_ipa_proxy', 'tools/cameras/cams4/still.py'):
            (self.work / name).parent.mkdir(parents=True, exist_ok=True)
            (self.work / name).touch()
        self.enterContext(patch.dict(capture.__globals__, RUNTIME=self.work, PHOTO_SIZE=(320, 240)))
        self.enterContext(patch.dict('os.environ', XDG_RUNTIME_DIR=str(self.work)))
        real = subprocess.run
        def camera(cmd, **kwargs):
            if cmd[0] != '/usr/bin/cam':
                return real(cmd, **kwargs)
            self.assertIn('--script=mode.yaml', cmd)
            self.assertIn('role=still,width=320,height=240,pixelformat=NV12', cmd)
            self.assertNotIn('LIBCAMERA_CAMSS_PHOTO', kwargs['env'])
            tmp = kwargs['cwd']
            self.assertEqual((tmp / 'mode.yaml').read_text(), self.shot.script())
            (tmp / 'still.bin').write_bytes(bytes([128]) * 320 * 360)
            return subprocess.CompletedProcess(cmd, 0, META, log)
        out = self.work / 'out.jpg'
        opts = dict(mode='pro', shutter=100, iso=400, focus=1, kelvin=6500)
        with patch('subprocess.run', side_effect=camera):
            log = LOG.replace('300', '500')
            with self.assertRaises(ValueError):
                capture('main', out, **opts)
            self.assertFalse(out.exists())
            log = LOG
            capture('main', out, **opts)
        with Image.open(out) as img:
            tags = img.getexif().get_ifd(34665)
            self.assertEqual(tags[34855], 400)
            self.assertAlmostEqual(float(tags[33434]), .009999)
            self.assertEqual(img.getexif()[274], 6)


if __name__ == '__main__':
    unittest.main()
