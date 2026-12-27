#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Drive compensated exposure on a private display and check the written JPEG."""
import os
from pathlib import Path
import struct
import subprocess as sp
import sys
import time

if not __debug__ or len(sys.argv) != 2 or sys.argv[1] not in ('simulate', 'pro', 'photo'):
    raise SystemExit('Specify simulate or pro or photo on the installed A52')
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


def image_level(path, mode, bias):
    assert path.is_file() and path.stat().st_mode & 0o777 == 0o600
    with path.open('rb') as image:
        assert image.read(12) == b'\xff\xd8\xff\xe1\x00\x5cExif\0\0'
        tiff = image.read(84)
    assert struct.unpack_from('<HHII', tiff, 10) == (274, 3, 1, 6)
    assert struct.unpack_from('<HHII', tiff, 40) == (33434, 5, 1, 68)
    assert struct.unpack_from('<HHII', tiff, 52) == (37380, 10, 1, 76)
    us, denominator = struct.unpack_from('<II', tiff, 68)
    assert us > 0 and denominator == 1_000_000
    assert struct.unpack_from('<ii', tiff, 76) == (bias * 2, 2)
    dims = sp.check_output(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_name,width,height',
                            '-of', 'csv=p=0', path], timeout=10).strip()
    assert dims == b'mjpeg,4624,3468'
    gray = sp.check_output(['ffmpeg', '-xerror', '-v', 'error', '-nostdin', '-threads', '1',
                            '-filter_threads', '1', '-noautorotate', '-i', path, '-frames:v', '1',
                            '-vf', 'extractplanes=y', '-threads', '1', '-pix_fmt', 'gray',
                            '-f', 'rawvideo', '-'], timeout=15)
    assert len(gray) == 4624 * 3468
    sample = gray[::53]
    assert max(sample) > min(sample)
    y = sum(sample) / len(sample)
    print('PASS', mode, 'EV', bias, 'exposure us', us, 'mean Y', round(y, 2))
    return y


if not device:
    actual = gst_run.run
    def synthetic(pipe, *args, **kwargs):
        if app.capture_mode in ('pro', 'photo'):
            assert app.manual.preview() in pipe and 'ae-enable=true' in pipe
        else:
            assert 'exposure-value=' not in pipe
        return actual('videotestsrc is-live=true ! ' + pipe.split('!', 1)[1], *args, **kwargs)
    gst_run.run = synthetic
    def save(cmd, **kwargs):
        assert cmd[1:-1] == ['--camera', 'main', '--mode', mode, '--ev', str(bias)]
        assert kwargs['check'] and app.stop.is_set()
        cmd[-1].touch(mode=0o600, exist_ok=False)
    patch('a52_photo.subprocess.run', side_effect=save).start()


def select(mode):
    app.lens.set_selected(next(i for i, t in enumerate(CHOICES) if t[2] == mode))


def preview():
    wait(ready, 20)
    assert app.manual.ev == bias
    assert app.window.measure(Gtk.Orientation.HORIZONTAL, -1).minimum <= 360
    assert app.preview.get_paintable().get_width() == 360
    seen = {}
    def enough():
        if ready() and app.frame:
            stamp, pixels = app.frame
            seen[stamp] = sum(pixels[1::159]) / len(pixels[1::159])
        return len(seen) >= 10
    wait(enough)
    return sorted(list(seen.values())[-5:])[2]


app.register(None)
assert not app.get_is_remote()
app.activate()
wait(app.window.is_active)
speed = app.pickers[0][0]
assert not app.ev_bar.get_visible()
for mode in ([sys.argv[1]] if device else ['photo', 'pro']):
    select(mode)
    if mode == 'pro':
        assert not app.ev_bar.get_visible() and app.iso_field.get_visible()
        speed.set_selected(len(pro.SPEEDS))
        assert app.auto_iso.get_visible() and not app.iso_field.get_visible()
    assert app.ev_bar.get_visible()
    levels, saved = [], []
    for bias in (-1, 1):
        app.bias.set_selected(pro.EV.index(bias))
        app.shutter.emit('clicked')
        levels.append(preview())
        app.shutter.emit('clicked')
        assert not app.shutter.get_sensitive() and not app.ev_bar.get_sensitive()
        wait(lambda: app.mode == 'idle', 92)
        output, = pictures().glob('*')
        assert output.name.startswith('A52-main-' + mode + '-')
        assert app.review.path == output and app.review.get_visible()
        if device:
            saved.append(image_level(output, mode, bias))
        output.unlink()
    if device:
        print('Preview mean green', *[round(x, 2) for x in levels])
        assert levels[1] > levels[0] + 3 and saved[1] > saved[0] + 3, 'Insufficient EV response'
    else:
        app.shutter.emit('clicked')
        wait(ready)
        app.bias.set_selected(pro.EV.index(-.5))
        assert not app.shutter.get_sensitive()
        wait(ready)
        assert app.manual.ev == -.5
        select('night')
        assert not app.ev_bar.get_visible() and not app.shutter.get_sensitive()
        wait(ready)
        assert app.manual is None
        app.hidden()
        wait(lambda: app.mode == 'idle')
    if mode == 'pro':
        select('pro')
        app.reset_pro()
        assert not app.ev_bar.get_visible() and app.bias.get_selected() == pro.EV.index(0)
        assert app.settings() == pro.Shot(50, 200)
app.window.close()
print('PASS exposure UI', sys.argv[1])
