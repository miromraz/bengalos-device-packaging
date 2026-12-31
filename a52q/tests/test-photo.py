#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Use synthetic frames, the real encoder and Pillow's independent decoder."""
from contextlib import redirect_stdout
from datetime import datetime
from io import BytesIO, StringIO
import os
from pathlib import Path
import re
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageOps

tool = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'photos/a52-photo'))
capture = tool['capture']
CAMERAS = {k: (*v[:3], 320, 240, v[-1]) for k, v in tool['CAMERAS'].items()}
# libjpeg's tables at quality 95, the ones in a photo of the stock camera
probe = BytesIO()
Image.new('RGB', (16, 16)).save(probe, 'JPEG', quality=95)
STANDARD = Image.open(probe).quantization
METER = 'Stock 3A daemon, pipeline delay 3\n3A converged after 22 warm-up frames\n'
ICP = 'ICP still: gain 2 lux 380\n'
SINGLE = METER + 'Photo type 0x000 at lux 180\n' + ICP
THREE = METER + '''Photo type 0x053 at lux 380
MFNR photo: 3 frames of 80.001 ms, ISO 400
MFNR photo: finished 1234 ms after its first frame
'''
NIGHT = METER + '''Photo type 0x0bc at lux 610
Night photo: 12 frames of 250.33 ms, ISO 3200
Night photo: merged in 1001 ms
''' + ICP


HDR = (METER + """Sensor delays: exposure 3, gain 3 frames
Photo type 0x063 at lux 370
HDR photo: type 0x063, EV 0 of 20.0238 ms, gain 10, EV -2 of 20.0238 ms, gain 2.5, EV 1 of 20.0238 ms, gain 20, EV 0 of 3 raws
""" + ''.join(f'HDR photo: raw {i}, frame {i*3}, EV {ev}: {i*50} ms, level 10, 1 of the first\n'
             for i, ev in enumerate((0, 0, 0, 0, -2, 1))) +
       'HDR photo: merged in 800 ms\nHDR photo: finished 6000 ms after its first frame\n')


LOW_HDR = (METER + """Sensor delays: exposure 3, gain 3 frames
Photo type 0x0a2 at lux 610
HDR photo: type 0x0a2, EV 0 of 20.0238 ms, gain 10, EV -3 of 10.01 ms, gain 2.5, EV 0 of 5 raws
""" + ''.join(f'HDR photo: raw {i}, frame {i*3}, EV {ev}: {i*50} ms, level 10, 1 of the first\n'
             for i, ev in enumerate((0, 0, 0, 0, 0, 0, -3))) +
           'HDR photo: merged in 800 ms\nHDR photo: finished 6000 ms after its first frame\n')


# Front's library takes one short exposure besides the merged picture.
FRONT_HDR = re.sub(r', EV 1 of [0-9.]+ ms, gain 20', '', re.sub(r'HDR photo: raw [35].*\n', '', HDR)).replace(
    'raw 4, frame 12', 'raw 3, frame 9')


class Photo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.target = self.root / 'image #1.JPG'
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.root)))
        self.enterContext(patch.dict(capture.__globals__, CAMERAS=CAMERAS))

    @staticmethod
    def synth(folder, camera, mode, w, h):
        (folder / 'still.bin').write_bytes(bytes(range(h)) * w + bytes([128]) * (w * h // 2))
        return 80001, 1, 835

    def test_round_trip(self):
        with patch.dict(capture.__globals__, acquire=self.synth):
            for camera, landscape, orientation in [('main', False, 6), ('front', False, 8),
                                                    ('wide', False, 6), ('macro', False, 6),
                                                    ('main', True, 1)]:
                capture(camera, self.target, landscape)
                self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)
                with Image.open(self.target) as jpg:
                    self.assertEqual(jpg.size, (320, 240))
                    exif = jpg.getexif()
                    self.assertEqual(set(exif), {271, 272, 274, 306, 34665})
                    self.assertEqual((exif[271], exif[272]), ('samsung', 'SM-A525F'))
                    shot = exif.get_ifd(34665)
                    self.assertEqual(shot[34855], 835)
                    self.assertEqual((shot[33437], shot[37386]), tool['LENS'][camera][:2])
                    self.assertEqual((shot[36864], shot[40960], shot[37121], shot[37380], shot[41988]), (b'0220', b'0100', b'\1\2\3\0', 0, 1))
                    self.assertEqual(shot[36867], exif[306])
                    taken = datetime.strptime(exif[306], '%Y:%m:%d %H:%M:%S')
                    self.assertLess(abs((datetime.now() - taken).total_seconds()), 30)
                    # The tables of the stock camera's own files (quality 95)
                    self.assertEqual(jpg.quantization, STANDARD)
                    self.assertEqual(exif[274], orientation)
                    self.assertAlmostEqual(float(exif.get_ifd(34665)[33434]), 0.080001)
                    self.assertEqual(ImageOps.exif_transpose(jpg).size,
                                     (320, 240) if landscape else (240, 320))
                self.target.unlink()
                self.assertEqual(list(self.root.iterdir()), [])

    def test_place(self):
        when = 1798707600       # 31 December 2026, 09:00 UTC
        for north, east, height in ((48.8584, 2.2945, 310.25), (-33.8568, -151.2153, None), (0.5, 0, -3)):
            header = tool['exif'](6, 10_000, 200, place=(north, east, height, when))
            photo = BytesIO()
            Image.new('L', (8, 8)).save(photo, 'JPEG')
            with Image.open(BytesIO(photo.getvalue()[:2] + header + photo.getvalue()[2:])) as jpg:
                exif = jpg.getexif()
                self.assertEqual(exif.get_ifd(34665)[34855], 200)
                found = exif.get_ifd(34853)
            for value, tag, sign in (north, 1, 'NS'), (east, 3, 'EW'):
                self.assertEqual(found[tag], sign[value < 0])
                degrees, minutes, seconds = map(float, found[tag + 1])
                self.assertAlmostEqual(degrees + minutes / 60 + seconds / 3600, abs(value), 7)
                self.assertTrue(minutes < 60 and seconds < 60 and degrees == int(degrees))
            self.assertEqual((found[29], [float(v) for v in found[7]]), ('2026:12:31', [9, 0, 0]))
            self.assertEqual(6 in found, height is not None)
            if height is not None:
                self.assertEqual((float(found[6]), bytes(found[5])), (abs(height), bytes((height < 0,))))

    def test_light(self):
        """The numbers of a photo that the stock driver took with Main: 1/50 s, f/1.8, ISO 309"""
        photo = BytesIO()
        Image.new('L', (8, 8)).save(photo, 'JPEG')
        header = tool['exif'](6, 20_000, 309)
        with Image.open(BytesIO(photo.getvalue()[:2] + header + photo.getvalue()[2:])) as jpg:
            shot = jpg.getexif().get_ifd(34665)
        self.assertAlmostEqual(float(shot[37377]), 5.643, 2)
        self.assertAlmostEqual(float(shot[37381]), 1.69, delta=.02)
        self.assertAlmostEqual(float(shot[37379]), .77, delta=.1)

    def test_refusals(self):
        with self.assertRaises(ValueError):
            capture('main', self.root / 'raw.bin')
        with self.assertRaises(ValueError):
            tool['exif'](6, 0)
        with patch.dict(capture.__globals__, RUNTIME=self.root):
            with self.assertRaisesRegex(ValueError, 'runtime'):
                capture('main', self.target)
        for lens, mode in (('front', 'pro'), ('wide', 'photo'), ('wide', 'pro'), ('macro', 'photo'),
                           ('macro', 'night'), ('macro', 'pro')):
            with self.assertRaisesRegex(ValueError, f'{lens} camera has only'):
                capture(lens, self.target, mode=mode)
        with self.assertRaisesRegex(ValueError, 'Main Photo'):
            capture('front', self.target, mode='photo', ev=1)

        def short(folder, camera, mode, w, h):
            (folder / 'still.bin').write_bytes(b'x')
            return 50000, 1, None
        with patch.dict(capture.__globals__, acquire=short):
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                capture('main', self.target)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_race(self):
        def collision(*args):
            self.target.write_bytes(b'owner')
            return self.synth(*args)
        with patch.dict(capture.__globals__, acquire=collision):
            with self.assertRaises(FileExistsError):
                capture('main', self.target)
            with self.assertRaises(FileExistsError):
                capture('main', self.target)
        self.assertEqual(self.target.read_bytes(), b'owner')
        self.assertEqual(list(self.root.iterdir()), [self.target])

    def runtime(self):
        runtime = self.root / 'runtime'
        for file in ('libcamera.so.0.7', 'libcamera-base.so.0.7', 'ipa/ipa_camss.so',
                     'ipa/ipa_camss.so.sign', 'camss_ipa_proxy', 'tools/cameras/cams4/still.py'):
            (runtime / file).parent.mkdir(exist_ok=True, parents=True)
            (runtime / file).touch()
        self.enterContext(patch.dict(capture.__globals__, RUNTIME=runtime))
        return runtime

    def test_reject_binned(self):
        self.runtime()
        shot = subprocess.CompletedProcess([], 0, 'ExposureTime = 50000', 'Native RAW 160x120 ')
        with patch('subprocess.run', return_value=shot) as cam:
            with self.assertRaisesRegex(ValueError, 'native'):
                capture('front', self.target)
            env = cam.call_args.kwargs['env']
            self.assertEqual(env['LIBCAMERA_CAMSS_FULL_SIZE'], 'native')
            self.assertEqual(env['LIBCAMERA_CAMSS_TINTLESS'], '1')
            self.assertNotIn('LIBCAMERA_CAMSS_3A_SOCKET', env)
            self.assertNotIn('LIBCAMERA_CAMSS_PHOTO', env)
            self.assertIn('--strict-formats', cam.call_args.args[0])

    def test_auxiliary_stills(self):
        self.runtime()
        for lens, route, name, size in [
                ('front', 'ac4b000/i2c-bus@0/camera@1a', 'front', (3264, 2448)),
                ('wide', 'ac4a000/i2c-bus@1/camera@2d', 'uw', (4000, 3000)),
                ('macro', 'ac4b000/i2c-bus@0/camera@3f', 'macro', (2576, 1932))]:
            mode = 'photo' if lens == 'front' else 'native'
            self.assertEqual(tool['FRONT_SIZE'] if lens == 'front' else tool['CAMERAS'][lens][3:5], size)
            acquire = tool['acquire']
            model = {'front': 'imx616', 'wide': 's5k3l6xx', 'macro': 'gc5035_macro'}[lens]
            path = f'a52q still: {model} {size[0]}x{size[1]}, multi-pass IPE\n'
            tuning = f'Stock tuning /run/a52q-3a/3a-{name}-samsung\n'
            good = tuning + METER + path + SINGLE[len(METER):]
            # Front merges five raws, the others three. The driver's ISO is on Main's scale.
            kind, count = ('085', 5) if lens == 'front' else ('053', 3)
            merged = (tuning + THREE.replace('053', kind).replace('3 frames of 80.001', f'{count} frames of 50.0'))
            iso = {'front': 562, 'wide': 835, 'macro': 759}[lens]
            for log in (good, good.replace(name + '-samsung', 'depth-samsung'),
                        good.replace(name + '-samsung', name + '-samsung-video'),
                        good.replace(ICP, ''), good + ICP, good + ' ERROR',
                        good.replace(path, ''), good.replace(model, 'other'), good + path,
                        good + 'a52q still: back to the padded frame without IPE settings',
                        good + 'a52q still: IPE node without IQ controls, passthrough',
                        good.replace(METER, ''), good + 'using the built-in AE and AWB',
                        merged, merged.replace(kind, '055' if count == 3 else '053'),
                        merged.replace('finished', 'merged in'), merged + ICP):
                shot = subprocess.CompletedProcess([], 0, 'ExposureTime = 50000\n\tAnalogueGain = 8.000000\n'
                                                   '\tDigitalGain = 1.500000\n', log)
                with self.subTest(lens=lens, log=log), patch('subprocess.run', return_value=shot) as cam:
                    if log not in (good, merged):
                        with self.assertRaises(ValueError):
                            acquire(self.root, lens, mode, *size)
                        continue
                    self.assertEqual(acquire(self.root, lens, mode, *size),
                                     (50000, 1, {'front': 444, 'wide': 660, 'macro': 600}[lens]) if log == good
                                     else (50000, count, iso))
                    cmd, = cam.call_args.args
                    env = cam.call_args.kwargs['env']
                    self.assertIn('/base/soc@0/cci@' + route, cmd)
                    self.assertIn('--strict-formats', cmd)
                    self.assertIn(f'role=still,width={size[0]},height={size[1]},pixelformat=NV12', cmd)
                    self.assertEqual(env['LIBCAMERA_CAMSS_CAMERAS'], name)
                    self.assertEqual(env['A52Q_TUNING_VARIANT'], 'samsung')
                    self.assertNotIn('LIBCAMERA_CAMSS_FULL_SIZE', env)
                    self.assertEqual(env['LIBCAMERA_CAMSS_PHOTO'], 'auto')
                    self.assertEqual((self.root / 'mode.yaml').read_text(), 'frames:\n  - 0:\n      HdrMode: 0\n')

            # Night and HDR through the same service
            for other, hdr, logs in (('night', 4, ((NIGHT, 12), (THREE.replace('053', kind).replace('3 f', f'{count} f'),
                                                                count))),
                                     ('hdr', 2, ((FRONT_HDR, 4) if lens == 'front' else (HDR, 6),
                                                 (path + SINGLE, 1)))):
                for log, count in logs if other in tool['MODES'][lens] else ():
                    us = 20023 if count in (4, 6) else 250330 if count == 12 else 80001
                    shot = subprocess.CompletedProcess([], 0, f'ExposureTime = {us}\n', tuning + log)
                    with self.subTest(lens=lens, mode=other, count=count), \
                            patch('subprocess.run', return_value=shot) as cam:
                        self.assertEqual(acquire(self.root, lens, other, *size)[:2], (us, count))
                        env = cam.call_args.kwargs['env']
                        self.assertEqual(env['LIBCAMERA_CAMSS_CAMERAS'], name)
                        self.assertEqual(env['LIBCAMERA_CAMSS_SENSOR_DELAYS'], '3,3')
                        self.assertNotIn('LIBCAMERA_CAMSS_3A_SOCKET', env)
                        self.assertEqual((self.root / 'mode.yaml').read_text(),
                                         f'frames:\n  - 0:\n      HdrMode: {hdr}\n')

    def test_modes(self):
        runtime = self.runtime()
        self.assertEqual(tool['PHOTO_SIZE'], (4624, 3468))
        self.enterContext(patch.dict(capture.__globals__, PHOTO_SIZE=(160, 120)))
        run = subprocess.run

        def camera(cmd, **kwargs):
            if cmd[0] == '/usr/bin/gst-launch-1.0':
                return run(cmd, **kwargs)
            env = kwargs['env']
            self.assertNotIn('LIBCAMERA_CAMSS_FULL_SIZE', env)
            self.assertNotIn('LIBCAMERA_CAMSS_3A_SOCKET', env)
            self.assertEqual(env['LIBCAMERA_CAMSS_PHOTO'], 'auto')
            self.assertEqual(env.get('LIBCAMERA_CAMSS_SENSOR_DELAYS'), '3,3' if mode in ('hdr', 'night') else None)
            self.assertEqual(env['LIBCAMERA_A52Q_IPE'], 'multi')
            self.assertIn('IPACamss:INFO', env['LIBCAMERA_LOG_LEVELS'])
            self.assertIn('--script=mode.yaml', cmd)
            self.assertIn('--strict-formats', cmd)
            self.assertIn('role=still,width=160,height=120,pixelformat=NV12', cmd)
            folder = kwargs['cwd']
            self.assertEqual((folder / 'mode.yaml').read_text(),
                             f'frames:\n  - 0:\n      HdrMode: {hdr}\n')
            self.synth(folder, 'main', mode, 160, 120)
            return subprocess.CompletedProcess(cmd, 0, f'\tExposureTime = {us}\n', log)

        five = THREE.replace('053', '055').replace('380', '450').replace('3 frames', '5 frames')
        for mode, hdr, count, us, log in [('photo', 0, 1, 80001, SINGLE),
                                           ('photo', 0, 3, 80001, THREE),
                                           ('photo', 0, 5, 80001, five),
                                           ('night', 4, 1, 80001, SINGLE),
                                           ('night', 4, 3, 80001, THREE),
                                           ('night', 4, 12, 250330, NIGHT),
                                           ('hdr', 2, 7, 20023, LOW_HDR),
                                           ('hdr', 2, 6, 20023, HDR),
                                           ('night', 4, 6, 20023, HDR),
                                           ('night', 4, 6, 250330, NIGHT.replace('12 frames', '6 frames'))]:
            with self.subTest(mode=mode, count=count), patch('subprocess.run', side_effect=camera), \
                    redirect_stdout(StringIO()) as out:
                capture('main', self.target, mode=mode)
                self.assertIn(f'{count} frame', out.getvalue())
                self.assertIn(f'{us} µs', out.getvalue())
                with Image.open(self.target) as jpg:
                    self.assertEqual(jpg.size, (160, 120))
                    exif = jpg.getexif()
                    self.assertEqual(exif[274], 6)
                    self.assertAlmostEqual(float(exif.get_ifd(34665)[33434]), us / 1e6)
                self.target.unlink()
                self.assertEqual(list(self.root.iterdir()), [runtime])

    def test_reject_hdr(self):
        for log in (LOW_HDR.replace('merged in', 'library error 24, taking the picture without HDR'),
                    LOW_HDR.replace('5 raws', '3 raws'), LOW_HDR.replace('frame 18', 'frame 17'),
                    LOW_HDR.replace('raw 4', 'raw 3'), LOW_HDR.replace('EV -3:', 'EV -2:'),
                    LOW_HDR.replace('finished', 'aborted'), LOW_HDR * 2,
                    HDR.replace('0x063', '0x0a2'), HDR.replace('EV 1:', 'EV -2:'),
                    HDR.replace('frame 15', 'frame 12'), HDR.replace('frame 15', 'frame 14'), HDR.replace('raw 2', 'raw 1'),
                    HDR.replace('3, gain 3', '2, gain 2'), HDR.replace('20.0238', '20.1'),
                    HDR.replace('merged in', 'library error 24, taking the picture without HDR'),
                    HDR.replace('finished', 'aborted'), HDR * 2, HDR + 'MFNR photo:', NIGHT):
            with self.subTest(log=log), self.assertRaises(ValueError):
                tool['confirmed_frames']('hdr', log, 20023)
        with self.assertRaises(ValueError):
            tool['confirmed_frames']('night', HDR.replace('3, gain 3', '2, gain 2'), 20023)
        self.assertEqual(tool['confirmed_frames']('photo', HDR, 20023), 6)      # Auto HDR
        for camera, log in (('front', HDR), ('front', LOW_HDR), ('main', FRONT_HDR), ('wide', FRONT_HDR)):
            with self.subTest(camera=camera), self.assertRaises(ValueError):
                tool['confirmed_frames']('hdr', log, 20023, camera)

    def test_reject_unconfirmed(self):
        runtime = self.runtime()
        for value in ('', '0', '-1', '250330.5', '250330\nExposureTime = 0'):
            shot = subprocess.CompletedProcess([], 0, f'ExposureTime = {value}', NIGHT)
            with self.subTest(value=value), patch('subprocess.run', return_value=shot):
                with self.assertRaisesRegex(ValueError, 'exposure time'):
                    capture('main', self.target, mode='night')
        for log in (NIGHT.replace('merged in', 'failed'), NIGHT.replace('12 frames', '5 frames'),
                    NIGHT.replace('0bc', '055'), NIGHT.replace('250.33', '125.33'),
                    NIGHT.replace(ICP, ''), NIGHT.replace(METER, ''), NIGHT * 2,
                    NIGHT + 'taking the first', NIGHT + 'No photos merged', NIGHT + ' ERROR',
                    NIGHT + 'keeping the preview exposure', NIGHT + 'Night photo: merged in 5 ms',
                    NIGHT.replace('Night', 'MFNR'), SINGLE + ICP, THREE + ICP):
            shot = subprocess.CompletedProcess([], 0, 'ExposureTime = 250330', log)
            with self.subTest(log=log), patch('subprocess.run', return_value=shot) as cam:
                with self.assertRaises(ValueError):
                    capture('main', self.target, mode='night')
                cam.assert_called_once()
                self.assertEqual(list(self.root.iterdir()), [runtime])
        for log in (THREE.replace('finished', 'failed'), THREE.replace('053', '055'), HDR,
                    THREE + ICP, THREE + 'taking one frame', SINGLE.replace(ICP, ''),
                    SINGLE.replace('000', '053'), SINGLE + 'using the built-in AE and AWB'):
            with self.subTest(log=log), self.assertRaises(ValueError):
                tool['confirmed_frames']('photo', log, 80001)

    def test_faces(self):
        self.runtime()
        with patch.object(Path, 'is_socket', return_value=True):
            for camera in CAMERAS:
                for mode, found in (('photo', '1'), ('hdr', '1'), ('native', None)):
                    env, _ = tool['environment'](self.root, camera, mode, None)
                    self.assertEqual(env.get('LIBCAMERA_CAMSS_FACE_DETECT'), found)

    def test_sensitivity(self):
        iso = tool['sensitivity']
        self.assertEqual(iso('main', '  AnalogueGain = 3.797000\n', ''), 100)
        self.assertEqual(iso('main', '  AnalogueGain = 3.797000\n', THREE), 400)
        self.assertIsNone(iso('main', '', ''))
        self.assertIsNone(iso('main', ' AnalogueGain = 1.0\n AnalogueGain = 2.0\n', ''))


if __name__ == '__main__':
    unittest.main()
