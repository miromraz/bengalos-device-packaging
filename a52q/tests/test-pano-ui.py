#!/usr/bin/env python3
"""Exercise the Panorama UI in a private Phoc session."""
import ctypes as c
import os
from pathlib import Path
import subprocess as sp
import sys
import time

if not __debug__ or sys.argv[1:] not in (['simulate'], ['--stationary'], ['--virtual']):
    raise SystemExit('Specify simulate or --stationary or --virtual inside a private display')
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
import panorama

app = Photo()
assert pictures() == here / 'Pictures/A52 Photo'
real = sys.argv[1] == '--stationary'
seen = 0


def virtual(description, seconds, *, on_frame, stop, frame_bytes):
    global seen
    assert 'width=1920,height=1088' in description and 'videocrop bottom=8' in description
    assert 'pulsesrc' not in description
    assert frame_bytes == 1080 * 1920 * 3
    generate = c.CDLL(str(here / 'scene.so')).scene
    generate.argtypes = [c.c_void_p] + [c.c_int]*6
    generate.restype = None
    data = c.create_string_buffer(frame_bytes)
    for n in range(5):
        if stop.is_set():
            return
        generate(data, n*387, n*13, 0, 1080, 1920, 1)
        if not n:
            on_frame(data.raw)
            if not app.collecting.wait(6):
                raise RuntimeError('No Start')
        on_frame(data.raw)
        seen += 1
        time.sleep(.12)
    if not stop.wait(7):
        raise RuntimeError('No Finish')


def wait(predicate, seconds=12):
    deadline = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError('Timed out in ' + app.mode + ' ' + app.status.get_text()[:36])
        GLib.MainContext.default().iteration(False)
        time.sleep(.005)


if not real:
    gst_run.run = virtual
app.register(None)
assert not app.get_is_remote()
app.activate()
wait(app.window.is_active)
app.lens.set_selected(next(i for i, t in enumerate(CHOICES) if t[2] == 'panorama'))
app.shutter.emit('clicked')
wait(lambda: app.mode == 'preview' and app.shutter.get_sensitive(), 18)
assert app.shutter.get_label() == 'Start sweep'
assert app.preview.get_paintable().get_width() == 288
assert app.window.measure(Gtk.Orientation.HORIZONTAL, -1).minimum <= 360
app.shutter.emit('clicked')
assert app.mode == 'sweep' and not app.lens.get_sensitive()
if real:
    observed = set()
    def enough():
        if app.last:
            observed.add(app.last)
        return len(observed) >= 14
    wait(enough)
    print('PASS stationary preview frames',len(observed),'accepted',len(app.sweep.frames))
else:
    wait(lambda: seen == 5)
    assert len(app.sweep.frames) == 5
app.shutter.emit('clicked')
wait(lambda: app.mode == 'idle', 30)
assert app.sweep is None and app.lens.get_sensitive()
if real:
    assert not list(pictures().glob('*')) and app.review.path is None
    assert 'No overlap' in app.status.get_text()
    print('PASS stationary refusal')
else:
    output, = pictures().glob('*')
    assert app.review.path == output and app.review.get_visible()
    assert output.stat().st_mode & 0o777 == 0o600
    dims = sp.check_output(['ffprobe','-v','error','-show_entries','stream=width,height',
                            '-of','csv=p=0',output]).strip()
    assert dims == b'2572,1708', dims
    sp.run(['ffmpeg','-nostdin','-v','error','-xerror','-threads','1','-i',output,
            '-f','null','-'],check=True)
    print('PASS virtual 5 views 2572x1708 full decode')
app.window.close()
print('PASS Panorama UI')
