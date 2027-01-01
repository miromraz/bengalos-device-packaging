#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Panorama of the installed A52 Photo on the phone, in a private compositor: test-stitcher-window.py FILM.mp4|- [DEGREES [wide]]
The camera runs, but the engine gets the pictures of a 3840x2160 film of a turn in one direction. Without a film the phone lies still.
"""
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path.home() / '.local/lib/a52-photo-ui'))
import a52_photo as photo
from a52_photo import GLib, Gtk, Gdk, camera_view, finder, panorama

here = Path.cwd()
assert os.environ['XDG_RUNTIME_DIR'] == str(here) and os.environ['XDG_CONFIG_HOME'] == str(here / 'config')
film, span, lens, *_ = *sys.argv[1:], *('-', 0, 'main')[len(sys.argv) - 1:]
film, span = film if film != '-' else None, float(span)
W, H = panorama.Stitcher.SIZE
app = photo.Photo()
shown, spent = [], []
real_fill, real_direct = panorama.Stitcher.fill, finder.direct
photo.pictures = lambda: here / 'Pictures'
last = None


def fill(self, picture):
    global last
    began = time.monotonic()
    real_fill(self, picture)
    spent.append(time.monotonic() - began)
    if film:
        last = source.stdout.read(W * H * 3 // 2) or last
        self.map[:self.size] = last


def direct(picture):
    texture = real_direct(picture)
    shown.append(time.monotonic())
    if not last:
        return texture
    make = Gdk.MemoryTextureBuilder()
    make.set_bytes(GLib.Bytes.new(last))
    make.set_width(W)
    make.set_height(H)
    make.set_format(Gdk.MemoryFormat.G8_B8R8_420)
    make.set_color_state(finder.camera_colours())
    for plane in (0, 1):
        make.set_offset(plane, plane * W * H)
        make.set_stride_for_plane(plane, W)
    return make.build()


def wait(until, seconds=20):
    end = time.monotonic() + seconds
    while not until():
        if time.monotonic() > end:
            raise TimeoutError(f'in {app.mode}: {app.status.get_text()}')
        GLib.MainContext.default().iteration(False)
        time.sleep(.002)


def picture(name):
    """What the window shows of the made-up room"""
    from gi.repository import Gsk
    shot = Gtk.Snapshot()
    app.finder.snapshot(shot, 720, 1280)
    renderer = Gsk.CairoRenderer()
    renderer.realize_for_display(Gdk.Display.get_default())
    renderer.render_texture(shot.to_node(), None).save_to_png(name)
    renderer.unrealize()


panorama.Stitcher.fill, finder.direct = fill, direct
app.register(None)
app.activate()
app.window.is_active = lambda: True       # nobody gives it the focus here
app.lens.set_selected([c[1:] for c in photo.CHOICES].index((lens, 'panorama')))
if app.mode == 'idle':
    app.shutter.emit('clicked')
wait(lambda: app.mode == 'preview' and app.capture_mode == 'panorama' and app.shutter.get_sensitive())
wait(lambda n=len(shown): len(shown) > n + 45)
print(f'viewfinder: {45 / (shown[-1] - shown[-46]):.1f} pictures/s, {app.finder.texture.get_width()}x{app.finder.texture.get_height()}')
if film:
    source = subprocess.Popen(['ffmpeg', '-v', 'error', '-i', film, '-f', 'rawvideo', '-pix_fmt', 'nv12', '-'], stdout=subprocess.PIPE)
app.shutter.emit('clicked')
assert app.mode == 'sweep' and app.shutter.get_label() == 'Finish'
sweep, began, first = app.sweep, time.monotonic(), len(shown)
light = sweep.light
print(f'light: held at {light}')
if film:
    wait(lambda: sweep.angle > span / 2 + 40 or sweep.over, 60)
    picture(os.environ.get('SHOT', 'shot.png'))
    print(f'{sweep.count} pictures, way {sweep.way}, at {sweep.at}, {app.status.get_text()}')
    wait(lambda: source.poll() is not None or sweep.over, 60)
else:
    wait(lambda: time.monotonic() - began > 3)
print(f'{sweep.count} pictures in {time.monotonic() - began:.1f} s, {sweep.hint}, viewfinder {(len(shown) - first) / (time.monotonic() - began):.0f} pictures/s, '
      f'copy {sorted(spent)[len(spent) // 2] * 1e3:.0f} ms, over {sweep.over}')
began = time.monotonic()
if app.mode == 'sweep' and not sweep.over:
    app.shutter.emit('clicked')
wait(lambda: app.sweep is not sweep and app.mode == 'preview', 40)      # as on stock, ready for the next one
files = list(photo.pictures().glob('*'))
print(f'end after {time.monotonic() - began:.1f} s: {app.notice!r}'.replace('\n', ' '))
assert sweep.process.poll() is not None
if film:
    output, = files
    assert app.review.path == output and output.stat().st_mode & 0o777 == 0o600
    size = subprocess.check_output(['ffprobe', '-v', 'quiet', '-show_entries', 'stream=width,height', '-of', 'csv=p=0', output], text=True).strip()
    print(f'photo: {size}, {output.stat().st_size} bytes')
    if 'KEEP' in os.environ:
        Path(os.environ['KEEP']).write_bytes(output.read_bytes())
else:
    assert not files and 'any direction' in app.notice
# The next mode has its usual viewfinder again.
finder.direct = real_direct
app.lens.set_selected([c[1:] for c in photo.CHOICES].index(('main', 'photo')))
if app.mode == 'idle':
    app.shutter.emit('clicked')
wait(lambda: app.mode == 'preview' and app.capture_mode == 'photo' and app.shutter.get_sensitive())
assert app.finder.guide is None and app.finder.size == (1440, 1080)
app.window.close()
wait(lambda: app.mode == 'idle')
print('PASS panorama window')
