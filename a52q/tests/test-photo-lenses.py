#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Switch rear lenses on a private display and verify the resulting still."""
import os
from pathlib import Path
import struct
import subprocess as sp
import sys
import time

sizes = {'wide': (4000, 3000), 'macro': (2576, 1932)}
if not __debug__ or len(sys.argv) != 2 or sys.argv[1] not in ('simulate', *sizes):
    raise SystemExit('Specify simulate or the lens to capture on the installed A52')
device = sys.argv[1] != 'simulate'
here = Path.cwd()
assert os.getenv('WLR_BACKENDS') == 'headless' and os.getenv('GDK_BACKEND') == 'wayland'
assert os.environ['XDG_RUNTIME_DIR'] == str(here) and (here / 'wayland-0').is_socket()
assert os.environ['WAYLAND_DISPLAY'] in ('wayland-0', str(here / 'wayland-0'))
assert not (here / 'bus').exists() and here.stat().st_mode & 0o777 == 0o700
assert os.environ['XDG_CONFIG_HOME'] == str(here / 'config')
if device:
    assert Path('/proc/device-tree/model').read_bytes() == b'Samsung Galaxy A52\0'
    assert here.is_relative_to(Path('/run/user') / str(os.getuid()))
    assert sp.check_output(['findmnt', '-rn', '-o', 'FSTYPE', '-T', here]).strip() == b'tmpfs'

sys.path.insert(0, str(Path.home() / '.local/lib/a52-photo-ui'))
from a52_photo import Photo, GLib, Gtk, pictures, CHOICES, gst_run
from a52_photo import viewfinder
from unittest.mock import patch

app = Photo()
assert pictures() == here / 'Pictures/A52 Photo'
assert not pictures().exists()
indices = {name: i for i, (_, name, mode) in enumerate(CHOICES) if mode is None}
for name, route in [('wide', 'ac4a000/i2c-bus@1/camera@2d'), ('macro', 'ac4b000/i2c-bus@0/camera@3f')]:
    pipeline = viewfinder(name)
    assert 'camera-name="/base/soc@0/cci@' + route + '"' in pipeline
    assert 'video-direction=90r' in pipeline and 'horiz' not in pipeline

def wait(predicate, seconds=12):
    deadline = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError('Timed out in ' + app.mode + ' ' + app.status.get_text()[:36])
        GLib.MainContext.default().iteration(False)
        time.sleep(.005)


def ready():
    return app.mode == 'preview' and app.fresh() and app.shutter.get_sensitive()


def check_image(path, lens):
    assert path.is_file() and path.stat().st_mode & 0o777 == 0o600
    with path.open('rb') as image:
        assert image.read(12) == b'\xff\xd8\xff\xe1\x00HExif\0\0'
        tiff = image.read(64)
    assert struct.unpack_from('<HHII', tiff, 10) == (274, 3, 1, 6)
    assert struct.unpack_from('<HHII', tiff, 40) == (33434, 5, 1, 56)
    us, denominator = struct.unpack_from('<II', tiff, 56)
    assert 0 < us <= 10_000_000 and denominator == 1_000_000
    w, h = sizes[lens]
    dims = sp.check_output(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_name,width,height',
                            '-of', 'csv=p=0', path], timeout=10).strip()
    assert dims == f'mjpeg,{w},{h}'.encode()
    gray = sp.check_output(['ffmpeg', '-xerror', '-v', 'error', '-nostdin', '-threads', '1',
                            '-filter_threads', '1', '-noautorotate', '-i', path, '-frames:v', '1',
                            '-vf', 'extractplanes=y', '-threads', '1', '-pix_fmt', 'gray',
                            '-f', 'rawvideo', '-'], timeout=15)
    assert len(gray) == w * h
    sample = sorted(gray[::53])
    assert sample[0] != sample[-1]
    print('PASS', lens, w, h, 'EXIF 6 us', us, 'median', sample[len(sample)//2],
          'p99', sample[len(sample)*99//100])


if not device:
    actual = gst_run.run
    def synthetic(pipe, *args, **kwargs):
        assert os.environ['LIBCAMERA_CAMSS_CAMERAS'] == 'front,uw,macro'
        return actual('videotestsrc is-live=true ! ' + pipe.split('!', 1)[1], *args, **kwargs)
    gst_run.run = synthetic
    def save(cmd, **kwargs):
        assert cmd[1:3] == ['--camera', target] and len(cmd) == 4
        assert kwargs['check'] and app.stop.is_set()
        cmd[-1].touch(mode=0o600, exist_ok=False)
    patch('a52_photo.subprocess.run', side_effect=save).start()

app.register(None)
assert not app.get_is_remote()
app.activate()
wait(app.window.is_active)
for target in ([sys.argv[1]] if device else sizes):
    other = 'wide' if target == 'macro' else 'macro'
    app.lens.set_selected(indices[other])
    app.shutter.emit('clicked')
    wait(ready, 18)
    assert app.camera == other
    app.lens.set_selected(indices[target])
    assert not app.shutter.get_sensitive()
    wait(ready, 18)
    assert app.camera == target and app.capture_mode is None
    assert app.window.measure(Gtk.Orientation.HORIZONTAL, -1).minimum <= 360
    assert app.preview.get_paintable().get_width() == 360
    if target == 'macro':
        assert '4 cm' in app.status.get_text()
    seen = set()
    def enough():
        if ready():
            seen.add(app.last)
        return len(seen) >= 5
    wait(enough)
    print('PASS switch', other, 'to', target, 'preview updates', len(seen))
    app.shutter.emit('clicked')
    assert not app.shutter.get_sensitive()
    wait(lambda: app.mode == 'idle', 90)
    output, = pictures().glob('*')
    assert output.name.startswith('A52-' + target + '-')
    assert app.review.path == output and app.review.get_visible()
    if device:
        check_image(output, target)
    output.unlink()
app.window.close()
print('PASS lens UI', sys.argv[1])
