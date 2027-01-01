#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic calibration, negative evidence checks and a JPEG round trip."""
from fractions import Fraction
import json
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
META = '''ExposureTime = 7999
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
        self.shot = pro.Shot('1/125', 400, 1, 6500)

    def test_controls(self):
        for speed in pro.SPEEDS:
            for iso in pro.ISO:
                for pos in pro.FOCUS:
                    s = pro.Shot(speed, iso, pos)
                    self.assertIn(f'ExposureTime: {round(1_000_000 * Fraction(speed))}\n', s.script())
                    self.assertIn(f'analogue-gain={iso*.035:.6f}', s.preview())
                    self.assertEqual('lens-position' in s.preview(), pos is not None)
                    self.assertEqual('AfMode: 0' in s.script(), pos is not None)
                    self.assertNotIn('ColourGains', s.script())
        self.assertIn('AwbEnable: false', self.shot.script())
        self.assertIn('awb-enable=false', self.shot.preview())

    def test_distances(self):
        kept = self.profile.read_text()
        rows = [[10, 190], [20, 170], [100, 130], [900, 95]]
        self.profile.write_text(json.dumps(json.loads(kept) | {'lens': rows}))
        self.assertEqual([pro.lens(d) for d in (10, 5, 2, 1, .2, .1, 0)], [190, 170, 155, 130, 112, 95, 95])
        _, far, near = pro.profile()
        for d in pro.FOCUS[1:]:
            self.assertEqual(round(far + float(f'{pro.dial(d):g}') * (near - far) / 10), pro.Shot('1/125', 400, d).code)
        for bad in ([], [[11, 190], [20, 170]], [[10, 190], [20, 190]], [[10, 190], [10, 170]], [[10, 1024], [20, 170]], [[10]], 5):
            self.profile.write_text(json.dumps(json.loads(kept) | {'lens': bad}))
            with self.assertRaises(ValueError):
                pro.profile()
        self.profile.write_text(kept)
        self.assertEqual((pro.lens(0), pro.lens(10)), (far, near))
        self.assertEqual((pro.dial(0), pro.dial(10)), (0, 10))

    def test_invalid(self):
        for args in [('1/32', 100), ('1/125', 900), ('1/125', 100, -1), ('1/125', 100, None, 5000)]:
            with self.assertRaises(ValueError):
                pro.Shot(*args)
        for data in ('{}', 'null', '[]', self.profile.read_text().replace('250', '800')):
            self.profile.write_text(data)
            with self.assertRaises(ValueError):
                pro.Shot('1/125', 400)
        for kwargs in (dict(mode='native', shutter='1/50'), dict(mode='pro'), dict(mode='pro', shutter='1/50', ev=0), dict(mode='hdr', iso=50)):
            with self.assertRaises(ValueError):
                capture('main', self.work / 'out.jpg', **kwargs)

    def test_auto_exposure(self):
        meta = META.replace('Mode = 1', 'Mode = 0')
        log = 'Stock 3A daemon, pipeline delay 3\n' + LOG.replace('gain 14', 'gain 19')
        for ev in pro.EV:
            shot = pro.Shot(None, None, 1, 6500, ev)
            shot.confirm(7999, meta, log)
            self.assertEqual(shot.options()[:2], ['--ev', f'{ev:g}'])
            self.assertIn(f'exposure-value={ev:g} ', shot.preview())
            self.assertIn(f'ExposureValue: {ev:g}\n', shot.script())
            self.assertIn('AeEnable: true', shot.script())
            self.assertIn('LensPosition: 1', shot.script())
            self.assertNotIn('AnalogueGain:', shot.script())
            self.assertNotIn('exposure-time=', shot.preview())
        for invalid in (-3, .25, 2.5, float('nan'), float('inf')):
            with self.assertRaises(ValueError):
                pro.AutoExposure(invalid)
        with self.assertRaises(ValueError):
            pro.Shot('1/50', 200, ev=0)
        for mode in ('hdr', 'night', 'native'):
            with self.assertRaises(ValueError):
                capture('main', self.work / 'bad.jpg', mode=mode, ev=1)
        pro.AutoExposure(1, locked=True).confirm(meta.replace('Mode = 0', 'Mode = 1'), log)
        with self.assertRaises(ValueError):
            pro.AutoExposure(1, locked=True).confirm(meta, log)
        for bad in (meta + meta, META, meta.replace('GainMode = 0', 'GainMode = 1')):
            with self.assertRaises(ValueError):
                shot.confirm(7999, bad, log)
        for bad in (LOG, log + 'using the built-in AE',
                    log + 'Ignoring unsupported control ExposureValue'):
            with self.assertRaises(ValueError):
                shot.confirm(7999, meta, bad)

    def test_half(self):
        """Shutter or ISO by hand, the metering sees to the other"""
        log = 'Stock 3A daemon, pipeline delay 3\n' + LOG
        meta = META.replace('Mode = 1', 'Mode = 0')
        slow, held = pro.Shot('1/125', None, 1, 6500, -1), pro.Shot(None, 400, 1, 6500)
        self.assertEqual(slow.options(), ['--ev', '-1', '--shutter', '1/125', '--focus', '1', '--kelvin', '6500'])
        self.assertEqual(held.options()[:4], ['--ev', '0', '--iso', '400'])
        self.assertIn('ae-enable=true exposure-value=-1 exposure-time-mode=manual exposure-time=8000 ', slow.preview())
        self.assertNotIn('analogue-gain', slow.preview())
        self.assertIn('analogue-gain-mode=manual analogue-gain=14.000000 ', held.preview())
        self.assertNotIn('exposure-time', held.preview())
        self.assertIn('AeEnable: true\n      ExposureValue: -1\n      ExposureTimeMode: 1\n      ExposureTime: 8000\n',
                      slow.script())
        self.assertNotIn('Gain', slow.script().replace('ColourGains', ''))
        slow_meta, held_meta = (meta.replace(name + ' = 0', name + ' = 1') for name in ('ExposureTimeMode', 'AnalogueGainMode'))
        slow.confirm(7999, slow_meta.replace('14.0', '9.0'), log)
        held.confirm(3333, held_meta.replace('14.0', '13.6'), log)
        for shot, us, bad in ((slow, 7999, meta), (slow, 7999, META), (slow, 7999, held_meta), (slow, 7800, slow_meta),
                              (held, 7999, slow_meta), (held, 7999, held_meta.replace('14.0', '13.0'))):
            with self.assertRaises(ValueError):
                shot.confirm(us, bad, log)

    def test_confirmation(self):
        self.shot.confirm(7999, META, LOG)
        for meta in (META + META, META.replace('= 1\n', '= 0\n'), META.replace('false', 'true'),
                     META.replace('14.0', '13.5'), META.replace('1.0', '1.5'), ''):
            with self.assertRaises(ValueError):
                self.shot.confirm(7999, meta, LOG)
        for log in (LOG + LOG, LOG + 'Lens to 255 in frame 3', LOG.replace('300', '301'),
                    LOG.replace('14 lux', '12 lux'), LOG.replace('1.8', '1.9'),
                    LOG + 'ERROR', LOG + 'Photo type 0x055', ''):
            with self.assertRaises(ValueError):
                self.shot.confirm(7999, META, log)
        with self.assertRaises(ValueError):
            self.shot.confirm(7800, META, LOG)
        # ISO 3200 needs the sensor's digital gain, too
        meta = META.replace('14.0', '32.0').replace('DigitalGain = 1.0', 'DigitalGain = 3.5')
        pro.Shot('0.5', 3200, 1, 6500).confirm(500000, meta, LOG.replace('gain 14', 'gain 112'))
        with self.assertRaises(ValueError):
            pro.Shot('0.5', 1600, 1, 6500).confirm(500000, meta, LOG.replace('gain 14', 'gain 112'))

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
        opts = dict(mode='pro', shutter='1/125', iso=400, focus=1, kelvin=6500)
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
            self.assertAlmostEqual(float(tags[33434]), .007999)
            self.assertEqual(img.getexif()[274], 6)

        def metered(cmd, **kwargs):
            if cmd[0] != '/usr/bin/cam':
                return real(cmd, **kwargs)
            tmp = kwargs['cwd']
            script = (tmp / 'mode.yaml').read_text()
            self.assertIn(f'ExposureValue: {ev:g}\n', script)
            self.assertIn('AeEnable: true\n', script)
            self.assertEqual('HdrMode: 0' in script, mode == 'photo')
            self.assertEqual('LIBCAMERA_CAMSS_PHOTO' in kwargs['env'], mode == 'photo')
            (tmp / 'still.bin').write_bytes(bytes([128]) * 320 * 360)
            log = 'Stock 3A daemon, pipeline delay 3\n' + LOG
            if mode == 'photo':
                log += 'Photo type 0x000 at lux 180\n'
            return subprocess.CompletedProcess(cmd, 0, META.replace('Mode = 1', 'Mode = 0'), log)
        for mode in ('photo', 'pro'):
            for ev in (-2, -.5, 0, 1.5, 2):
                out.unlink()
                with patch('subprocess.run', side_effect=metered):
                    capture('main', out, mode=mode, ev=ev)
                with Image.open(out) as img:
                    tags = img.getexif().get_ifd(34665)
                    self.assertEqual(tags[34855], round(14 * 100 / 3.797))
                    self.assertEqual(float(tags[37380]), ev)
                    self.assertAlmostEqual(float(tags[33434]), .007999)


if __name__ == '__main__':
    unittest.main()
