"""Simulate selection in GTK. Only --installed-4k captures on a phone."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
import time

device = sys.argv[1:] == ['--installed-4k']
if not __debug__ or not (device or len(sys.argv) == 1):
    raise SystemExit('Run without optimization and with no arguments or --installed-4k')
if device:
    if Path('/proc/device-tree/model').read_bytes() != b'Samsung Galaxy A52\0':
        raise SystemExit('Wrong model')
    root = Path(os.environ['TMPDIR']).resolve()
    assert root.is_relative_to(Path('/run/user') / str(os.getuid()))
    assert root.stat().st_mode & 0o777 == 0o700
    assert subprocess.check_output(['findmnt', '-rn', '-o', 'FSTYPE', '-T', root]).strip() == b'tmpfs'

base = Path.home() / '.local/lib/a52-video' if device else Path(__file__).resolve().parents[1] / 'recording'
sys.path.insert(0, str(base))
from a52_video import Video, GLib
import frame_picker

steps = []
started = time.monotonic()


def check_saved(photo, index):
    # Independent reference, select by ordinal with no seek.
    sequential = subprocess.check_output([
        'ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-threads', '3', '-i', clip,
        '-map', '0:v:0', '-filter_threads', '2', '-vf', f"select='eq(n,{index})'",
        '-frames:v', '1', '-fps_mode', 'passthrough', '-c:v', 'mjpeg', '-pix_fmt',
        'yuvj420p', '-threads', '2', '-q:v', '2', '-f', 'image2pipe', 'pipe:1',
    ], timeout=35)
    assert photo.read_bytes() == sequential
    assert photo.stat().st_mode & 0o777 == 0o600
    info = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-show_entries', 'stream=codec_name,width,height',
        '-of', 'json', photo]))['streams']
    assert len(info) == 1 and info[0]['codec_name'] == 'mjpeg'
    size = info[0]['width'], info[0]['height']
    assert size == ((2160, 3840) if device else (272, 480)), size
    print('PASS selected frame equals sequential decode, JPEG size', size, 'mode 0600')


def drive():
    try:
        if time.monotonic() - started > 60:
            raise TimeoutError(steps)
        if not app.window:
            return True
        step = steps[-1] if steps else None
        if not step:
            assert app.library.get_visible() and not app.last.get_visible()
            if device:
                app.resolution.set_selected(1)
                app.button.emit('clicked')
                steps.append('open')
            else:
                # Exercise Open video and the file-dialog reply independently
                # of the desktop portal. A dismissed dialog must stay idle.
                with patch('a52_video.Gtk.FileDialog') as dialog:
                    from gi.repository import Gio, Gtk
                    app.browse.emit('clicked')
                    chooser = dialog.return_value
                    chooser.open.assert_called_once_with(app.window, None, app.chosen)
                    chooser.open_finish.side_effect = GLib.Error.new_literal(
                        Gtk.DialogError.quark(), 'Cancelled', Gtk.DialogError.DISMISSED)
                    app.chosen(chooser, None)
                    assert not hasattr(app, 'picker')
                    chooser.open_finish.side_effect = None
                    chooser.open_finish.return_value = Gio.File.new_for_path(str(clip))
                    app.chosen(chooser, None)
                steps.append('picker')
        elif step == 'open' and app.mode == 'preview' and app.first:
            assert not app.library.get_visible()
            app.button.emit('clicked')
            steps.append('record')
        elif step == 'record' and app.mode == 'recording' and app.first:
            if time.monotonic() - app.first > 3:
                app.button.emit('clicked')
                steps.append('save clip')
        elif step in ('open', 'record', 'save clip') and app.mode == 'idle':
            assert clip.exists() and app.last.get_visible(), app.status.get_text()
            app.last.emit('clicked')
            steps.append('picker')
        elif step in ('picker', 'seek', 'next', 'previous', 'save'):
            picker = app.picker
            if picker.busy or picker.debounce is not None:
                return True
            assert picker.save.get_sensitive(), picker.info.get_text()
            assert picker.view.get_paintable() is not None
            total = len(picker.video.pts)
            assert total > 30
            target = total * 2 // 3
            if step == 'picker':
                assert picker.index == 0 and not picker.previous.get_sensitive()
                picker.scale.set_value(total-1)
                picker.scale.set_value(target)
                assert not picker.save.get_sensitive()
                steps.append('seek')
            elif step == 'seek':
                assert picker.index == target
                picker.next.emit('clicked')
                steps.append('next')
            elif step == 'next':
                assert picker.index == target + 1
                picker.previous.emit('clicked')
                steps.append('previous')
            elif step == 'previous':
                assert picker.index == target
                picker.save.emit('clicked')
                assert not picker.save.get_sensitive()
                steps.append('save')
            else:
                assert picker.info.get_text().startswith('Saved in'), picker.info.get_text()
                files = list(photos.iterdir())
                assert len(files) == 1 and files[0].read_bytes() == picker.photo
                print('Selected', target+1, 'of', total, 'at', round(picker.video.seconds(target), 4))
                app.selection = files[0], target
                picker.close()
                app.window.close()
                steps.append('closed')
                return False
    except Exception as exc:
        print(type(exc).__name__, str(exc), steps, flush=True)
        if hasattr(app, 'picker'):
            app.picker.close()
        app.window.close()
        return False
    return True


with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    photos = folder / 'Pictures'
    clip = folder / 'sample.mp4'
    if not device:
        source = folder / 'source.mp4'
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                        'testsrc2=size=480x272:rate=30:duration=2', '-c:v', 'libx264',
                        '-threads', '2', '-g', '12', source], check=True)
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-display_rotation:v:0', '-90',
                        '-i', source, '-c', 'copy', clip], check=True)
    frame_picker.pictures = lambda: photos
    app = Video()
    app.destination = lambda: clip
    GLib.timeout_add(70, drive)
    assert app.run([]) == 0 and steps[-1] == 'closed', steps
    check_saved(*app.selection)
    print('PASS', steps, 'device' if device else 'simulated')
