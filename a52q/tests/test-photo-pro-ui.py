#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Drive Main Pro on a private display and check the written JPEG."""
import os
from pathlib import Path
import struct
import subprocess as sp
import sys
import time

if not __debug__ or len(sys.argv) != 2 or sys.argv[1] not in ('simulate', '--installed'):
    raise SystemExit('Specify simulate or --installed on the installed A52')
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
import pro
from unittest.mock import patch

if not device:
    patch.object(pro, 'presets', return_value=[(6500, 1.5, 1.8)]).start()

app = Photo()
assert pictures() == here / 'Pictures/A52 Photo'
assert not pictures().exists()
def wait(predicate, seconds=12):
    deadline = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError('Timed out in ' + app.mode + ' ' + app.status.get_text()[:36])
        GLib.MainContext.default().iteration(False)
        time.sleep(.005)


def ready():
    return app.mode == 'preview' and app.fresh() and app.shutter.get_sensitive()


def check_image(path):
    assert path.is_file() and path.stat().st_mode & 0o777 == 0o600
    with path.open('rb') as image:
        assert image.read(12) == b'\xff\xd8\xff\xe1\x00TExif\0\0'
        tiff = image.read(76)
    assert struct.unpack_from('<HHII', tiff, 10) == (274, 3, 1, 6)
    assert struct.unpack_from('<HHII', tiff, 40) == (33434, 5, 1, 68)
    assert struct.unpack_from('<HHII', tiff, 52) == (34855, 3, 1, 400)
    us, denominator = struct.unpack_from('<II', tiff, 68)
    assert abs(us - 10_000) <= 10 and denominator == 1_000_000
    w, h = 4624, 3468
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
    print('PASS Pro ISO 400', w, h, 'EXIF 6 us', us, 'median', sample[len(sample)//2],
          'p99', sample[len(sample)*99//100])


if not device:
    actual = gst_run.run
    def synthetic(pipe, *args, **kwargs):
        assert app.manual.preview() in pipe and 'ae-enable=false' in pipe
        return actual('videotestsrc is-live=true ! ' + pipe.split('!', 1)[1], *args, **kwargs)
    gst_run.run = synthetic
    def save(cmd, **kwargs):
        assert cmd[1:-1] == ['--camera', 'main', '--mode', 'pro', *app.manual.options()]
        assert kwargs['check'] and app.stop.is_set()
        cmd[-1].touch(mode=0o600, exist_ok=False)
    patch('a52_photo.subprocess.run', side_effect=save).start()

app.register(None)
assert not app.get_is_remote()
app.activate()
wait(app.window.is_active)
assert not app.panel.get_visible()
app.lens.set_selected(next(i for i, t in enumerate(CHOICES) if t[2] == 'pro'))
assert app.panel.get_visible()
speed, iso, focus, wb = (p for p, _ in app.pickers)
speed.set_selected(pro.SPEEDS.index(1000))
iso.set_selected(pro.ISO.index(400))
focus.set_selected(pro.FOCUS.index(1))
wb.set_selected(app.temps.index(6500))
app.shutter.emit('clicked')


def observe(denominator):
    wait(ready, 20)
    assert app.manual == pro.Shot(denominator, 400, 1, 6500)
    assert app.window.measure(Gtk.Orientation.HORIZONTAL, -1).minimum <= 360
    assert app.preview.get_paintable().get_width() == 360
    seen = {}
    def enough():
        if ready() and app.frame:
            stamp, pixels = app.frame
            seen[stamp] = sum(pixels[1::159]) / len(pixels[1::159])
        return len(seen) >= 8
    wait(enough)
    return sorted(list(seen.values())[-5:])[2]


dark = observe(1000)
speed.set_selected(pro.SPEEDS.index(100))
assert not app.shutter.get_sensitive() and not app.panel.get_sensitive()
light = observe(100)
print('Preview mean green', round(dark, 2), round(light, 2))
app.shutter.emit('clicked')
assert not app.shutter.get_sensitive() and not app.panel.get_sensitive()
wait(lambda: app.mode == 'idle', 92)
output, = pictures().glob('*')
assert output.name.startswith('A52-main-pro-')
assert app.review.path == output and app.review.get_visible()
if device:
    check_image(output)
    assert light > dark + 3, 'No clear shutter response in this scene'
output.unlink()
app.reset_pro()
assert app.settings() == pro.Shot(50, 200)
app.lens.set_selected(0)
assert not app.panel.get_visible()
app.window.close()
print('PASS Pro UI', sys.argv[1])
