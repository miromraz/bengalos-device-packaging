#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Run inside a fresh headless Phoc session with synthetic media only."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from unittest.mock import patch

if not __debug__ or len(sys.argv) != 2 or sys.argv[1] not in (
        'photo', 'video', 'rotation', '--installed-photo', '--installed-video', '--installed-rotation'):
    raise SystemExit('Specify photo or video under the private session runner')
device = sys.argv[1].startswith('--installed-')
rotation = sys.argv[1].endswith('rotation')
photo = sys.argv[1].endswith('photo')
here = Path.cwd()
assert os.getenv('WLR_BACKENDS') == 'headless' and os.getenv('GDK_BACKEND') == 'wayland'
assert os.environ['XDG_RUNTIME_DIR'] == str(here) and (here / 'wayland-0').is_socket()
assert os.environ['WAYLAND_DISPLAY'] in ('wayland-0', str(here / 'wayland-0'))
assert not (here / 'bus').exists() and here.stat().st_mode & 0o777 == 0o700
assert os.environ['XDG_CONFIG_HOME'] == str(here / 'config')
if device:
    assert Path('/proc/device-tree/model').read_bytes() == b'Samsung Galaxy A52\0'
    assert here.is_relative_to(Path('/run/user') / str(os.getuid()))
    assert subprocess.check_output(['findmnt', '-rn', '-o', 'FSTYPE', '-T', here]).strip() == b'tmpfs'
    sys.path.insert(0, str(Path.home() / '.local/lib' / ('a52-photo-ui' if photo else 'a52-video')))
else:
    base = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(base / 'photos'), str(base / 'recording')]

if photo:
    import a52_photo
    app = a52_photo.Photo()
    folder = a52_photo.pictures()
else:
    import a52_video
    app = a52_video.Video()
    folder = app.video_folder()
from gi.repository import GioUnix, GLib, Gtk

assert folder.is_relative_to(here)
folder.mkdir(parents=True, exist_ok=True)
path = folder / ('Still #1 %.jpg' if photo else 'Clip #1 %.mp4')
shutil.copyfile('rotated.mp4' if rotation else ('still.jpg' if photo else 'clip.mp4'), path)
app.register(None)
assert not app.get_is_remote()
app.activate()
button = app.review
assert not button.get_visible()


def pump():
    context = GLib.MainContext.default()
    while context.pending():
        context.iteration(False)
    time.sleep(.04)


def save():
    if photo:
        with patch.object(a52_photo, 'save', return_value=path):
            app.camera, app.capture_mode = 'main', None
            app.worker(True)
    else:
        with patch.object(a52_video.recorder, 'record', return_value=True), \
                patch.object(app, 'destination', return_value=path):
            app.worker(True, 1080, None, 'main', False)
    pump()
    assert button.get_visible() and button.path == path
    if not photo:
        assert app.last.get_visible() and app.last_clip == path


save()
if not rotation:
    if photo:
        app.finished('Save failed')
    else:
        app.finished(here / 'failed.mp4', 'Save failed')
    assert button.path == path and button.get_visible()
    with patch.object(GioUnix.DesktopAppInfo, 'new') as lookup:
        app.mode = 'preview'
        button.emit('clicked')
        app.mode = 'idle'
        app.closing = True
        button.emit('clicked')
        app.closing = False
        lookup.assert_not_called()
        lookup.return_value.launch.return_value = False
        button.emit('clicked')
        lookup.assert_called_once_with('org.gnome.Loupe.desktop' if photo else 'org.sigxcpu.Livi.desktop')
        assert app.status.get_text().startswith('Could not start')
        lookup.return_value.launch.side_effect = GLib.Error('viewer failed')
        app.status.set_text('')
        button.emit('clicked')
        assert app.status.get_text().startswith('Could not start')
    with patch.object(button, 'desktop_id', 'org.a52q.DoesNotExist.desktop'):
        app.status.set_text('')
        button.emit('clicked')
        assert app.status.get_text().startswith('Could not start')
    path.rename(here / 'moved')
    button.emit('clicked')
    assert not button.get_visible() and button.path is None
    path.symlink_to(here / 'moved')
    save()
    (button if photo else app.last).emit('clicked')
    assert not button.get_visible() and button.path is None
    assert photo or not app.last.get_visible()
    path.unlink()
    (here / 'moved').rename(path)
    save()
    width = app.window.measure(Gtk.Orientation.HORIZONTAL, -1).minimum
    print('PASS save, failure, missing file, symlink, busy and missing viewer. Minimum width', width)
    assert width <= 360


def matches(color):
    # Only the synthetic headless display. No screen data is saved.
    data = subprocess.check_output(['./grim', '-t', 'ppm', '-'], timeout=3)
    magic, size, maximum, rgb = data.split(b'\n', 3)
    assert magic == b'P6' and maximum == b'255'
    w, h = map(int, size.split())
    assert len(rgb) == w * h * 3
    for y in range(40, 61, 5):
        if rotation:
            if y == 50:
                continue
            color = (255, 0, 0) if y < 50 else (0, 255, 0)
        for x in range(45, 56, 5):
            i = 3 * ((h * y // 100) * w + w * x // 100)
            if any(abs(a - b) > 60 for a, b in zip(rgb[i:i+3], color)):
                return False
    return True


button.emit('clicked')
colors = [(255, 0, 255)] if photo else [(255, 0, 0), (0, 255, 0)]
for color in ([None] if rotation else colors):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        pump()
        if not app.window.is_active() and matches(color):
            break
        time.sleep(.12)
    else:
        raise TimeoutError('No matching viewer frame')
    if rotation:
        print('PASS 1080p rotated clockwise')
        if device:
            for process in Path('/proc').glob('[0-9]*'):
                try:
                    if process.stat().st_uid != os.getuid() or (process / 'comm').read_text().strip() != 'livi':
                        continue
                    for fd in (process / 'fd').iterdir():
                        node = Path(os.readlink(fd))
                        if node.parent == Path('/dev') and node.name.startswith('video'):
                            name = Path('/sys/class/video4linux') / node.name / 'name'
                            if name.read_text().strip() == 'qcom-venus-decoder':
                                print('PASS Livi has Venus decoder open')
                except OSError:
                    continue
    else:
        print('PASS viewer color', *color)
assert app.mode == 'idle'
app.window.destroy()
print('PASS displayed', button.viewer)
