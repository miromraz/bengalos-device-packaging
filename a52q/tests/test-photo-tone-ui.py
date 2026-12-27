#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise live Pro tone on a private display. Only aggregate values leave the test."""
import os
from pathlib import Path
import subprocess as sp
import sys
import time

if not __debug__ or len(sys.argv) != 2 or sys.argv[1] not in ('simulate', 'tone'):
    raise SystemExit('Specify simulate or tone on the installed A52')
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


def decode(source, fmt):
    from_pipe = isinstance(source, bytes)
    name = '-' if from_pipe else source
    return sp.check_output(['ffmpeg', '-xerror', '-v', 'error', '-nostdin', '-threads', '1',
                            '-filter_threads', '1', '-noautorotate', '-i', name, '-frames:v', '1',
                            '-threads', '1', '-pix_fmt', fmt, '-f', 'rawvideo', '-'],
                           input=source if from_pipe else None, timeout=16)


def average(samples):
    return round(sum(samples) / len(samples), 2)


def preview(sign):
    image = app.preview.get_paintable()
    assert image.get_width() == 360 and image.get_height() == 480
    rgb = decode(image.save_to_png_bytes().get_data(), 'rgb24')
    assert len(rgb) == 360 * 480 * 3
    r, g, b = [average(rgb[i::51]) for i in range(3)]
    print('PASS preview RGB', r, g, b, flush=True)
    assert sign * (r - g) > 5 and sign * (b - g) > 5, 'Preview tint did not change'


def saved(path, sign):
    assert path.is_file() and path.stat().st_mode & 0o777 == 0o600
    raw = decode(path, 'yuvj420p')
    size = 4624 * 3468
    assert len(raw) == size * 3 // 2
    y, u, v = [average(raw[a:b:53]) for a, b in (
        (0, size), (size, size * 5 // 4), (size * 5 // 4, len(raw)))]
    print('PASS JPEG Y U V', y, u, v, flush=True)
    assert abs(u - (128 + sign * 16)) < 1 and abs(v - u) < 1, 'JPEG tone mismatch'
    return y


if not device:
    actual = gst_run.run

    def synthetic(pipe, *args, **kwargs):
        return actual('videotestsrc is-live=true ! ' + pipe.split('!', 1)[1], *args, **kwargs)

    gst_run.run = synthetic

    real_run = sp.run

    def save(cmd, **kwargs):
        if cmd[0] == 'ffmpeg':
            return real_run(cmd, **kwargs)
        assert cmd[1:-1] == ['--camera', 'main', '--mode', 'pro',
                             '--shutter', '50', '--iso', '200', *expected.options()]
        assert kwargs['check'] and app.stop.is_set()
        cmd[-1].touch(mode=0o600, exist_ok=False)

    patch('a52_photo.subprocess.run', side_effect=save).start()


def select(mode):
    app.lens.set_selected(next(i for i, t in enumerate(CHOICES) if t[2] == mode))


app.register(None)
assert not app.get_is_remote()
app.activate()
wait(app.window.is_active)
try:
    select('pro')
    assert app.tone == pro.Tone()
    levels = []
    for sign in (-1, 1):
        app.shutter.emit('clicked')
        wait(ready, 20)
        assert app.panel.get_sensitive() and app.panel.get_visible()
        assert app.window.measure(Gtk.Orientation.HORIZONTAL, -1).minimum <= 360
        assert app.preview.get_height() > 0
        session = app.stop
        expected = pro.Tone(-2, 6 * sign, 8 * sign, -10, 8 * sign)
        for i, key in enumerate(pro.TONE_FIELDS):
            app.tone_field.set_selected(i)
            app.level.set_value(getattr(expected, key))
            previous = app.last
            wait(lambda: ready() and app.last != previous)
            assert session is app.stop and not session.is_set()
            assert getattr(app.tone, key) == getattr(expected, key)
        assert app.tone == expected
        app.tone_field.set_selected(0)
        assert app.level.get_value() == expected.contrast and app.tone == expected
        preview(sign)
        wait(ready)
        app.shutter.emit('clicked')
        assert not app.panel.get_sensitive() and app.capture_tone == expected
        wait(lambda: app.mode == 'idle', 75)
        output, = pictures().glob('*')
        assert output.name.startswith('A52-main-pro-') and app.review.path == output
        if device:
            levels.append(saved(output, sign))
        output.unlink()
        select('photo')
        assert not app.panel.get_visible() and app.settings() is None
        select('pro')
        app.reset_pro()
        assert app.tone == pro.Tone() and app.level.get_value() == 0 and not app.tone.options()
    if device:
        assert levels[1] > levels[0] + 1, 'Insufficient luma response'
finally:
    if app.mode == 'preview':
        app.hidden()
        wait(lambda: app.mode == 'idle')
    app.window.close()
print('PASS tone UI', sys.argv[1])
