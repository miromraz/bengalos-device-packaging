#!/usr/bin/env python3
"""Exercise the GTK timer and generated files in a private Phoc session."""
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import time
from unittest.mock import patch

if not __debug__ or sys.argv[1:] not in (['simulate'], ['--installed'], ['--replay']):
    raise SystemExit('Specify simulate or --installed or --replay inside a private display')
device = sys.argv[1] != 'simulate'
early = sys.argv[1] == '--replay'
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
    sys.path.insert(0, str(Path.home() / '.local/lib/a52-video'))
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'recording'))

from a52_video import Video, Gtk, GLib, pictures
import recorder
import single_take
from frames import Frames


def mock_record(output, height, seconds, *, on_frame, stop, camera, stabilize, hyperlapse, **kwargs):
    assert (camera, height, seconds) == ('main', 1080, 10)
    assert not stabilize and not hyperlapse
    on_frame(bytes(288 * 512 * 3))
    assert stop.wait(14)
    sp.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=1920x1080:rate=30:duration=2',
            '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo:d=2', '-threads', '1',
            '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'aac', 'fixture.mp4'], check=True)
    sp.run(['ffmpeg', '-v', 'error', '-display_rotation:v:0', '-90', '-i', 'fixture.mp4',
            '-c', 'copy', output], check=True)
    output.chmod(0o600)


if not device:
    recorder.source = lambda *a, **k: 'videotestsrc is-live=true ! '
    recorder.record = mock_record
app = Video()
assert app.video_folder() == here / 'Videos' and pictures() == here / 'Pictures/A52 Video'
app.register(None)
assert not app.get_is_remote()
app.activate()


def wait_for(predicate, seconds):
    end = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() > end:
            raise TimeoutError('Timed out during ' + app.mode)
        GLib.MainContext.default().iteration(False)
        time.sleep(.005)


wait_for(app.window.is_active, 5)
app.resolution.set_selected(1)
app.take.set_active(True)
assert not app.resolution.get_selected() and not app.resolution.get_sensitive()
app.take.set_active(False)
assert app.resolution.get_sensitive()
app.take.set_active(True)
app.button.emit('clicked')
wait_for(lambda: app.mode == 'preview' and app.button.get_sensitive(), 12)
assert 'Single Take' in app.status.get_text()
app.button.emit('clicked')
wait_for(lambda: app.mode == 'recording' and app.first is not None, 12)
assert not app.take.get_sensitive() and 'Microphone on' in app.status.get_text()
start = app.first
if early:
    wait_for(lambda: time.monotonic() - start >= 4, 6)
    assert app.button.get_sensitive() and app.mode == 'recording'
    app.button.emit('clicked')
wait_for(lambda: app.mode != 'recording', 13)
elapsed = time.monotonic() - start
assert (4 <= elapsed < 5) if early else (10 <= elapsed < 11.5)
print('PASS early stop ms' if early else 'PASS automatic stop ms', round(elapsed * 1000))
wait_for(lambda: app.mode == 'idle', 50)
assert app.last_clip and app.review.get_visible() and app.best.get_visible()
assert 'incomplete' not in app.status.get_text()
assert app.window.measure(Gtk.Orientation.HORIZONTAL, -1).minimum <= 360
assert app.take.get_sensitive() and not app.resolution.get_sensitive()
clip = app.last_clip
assert clip.parent == app.video_folder() and clip.stat().st_mode & 0o777 == 0o600
assert not list(clip.parent.glob('*.mkv'))
photos = list(pictures().glob('*.jpg'))
assert 2 <= len(photos) <= 4 and app.best.path in photos and '-best-' in app.best.path.name
video, v, a = recorder.probe(str(clip))
if device:
    if early:
        assert 3.8 <= v[1] <= 5 and 110 <= v[2] <= 150 and a[2] > 170
    else:
        assert 9.5 <= v[1] <= 11 and 280 <= v[2] <= 330 and a[2] > 420
assert video['width'] == 1920 and video['height'] == 1080 and video['side_data_list'][0]['rotation'] == -90
sp.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-threads', '2', '-noautorotate',
        '-i', clip, '-map', '0:v', '-map', '0:a', '-fps_mode', 'passthrough',
        '-enc_time_base:v', 'demux', '-f', 'null', '-'], check=True, timeout=30)
replay = app.replay.path
assert replay and app.replay.get_visible() and replay != clip
assert app.review.path == clip and replay.parent == clip.parent
assert replay.stat().st_mode & 0o777 == 0o600 and 'replay' in app.status.get_text()
assert not list(clip.parent.glob('.a52-replay-*'))
single_take.check_replay(replay)
raw = sp.check_output(['ffmpeg', '-v', 'error', '-nostdin', '-xerror', '-threads', '2',
                       '-filter_threads', '1', '-i', replay, '-vf', 'scale=54:96,format=gray',
                       '-fps_mode', 'passthrough', '-c:v', 'rawvideo', '-threads', '1',
                       '-f', 'rawvideo', '-'], timeout=25)
part = 45 * 54 * 96
assert len(raw) == 3*part and raw[:part] == raw[part:part*2] == raw[part*2:]
print('PASS replay 135 frames silent 1080x1920, three matching sections')
source = Frames(clip)
mono = 0
for photo in photos:
    assert photo.stat().st_mode & 0o777 == 0o600
    index = int(photo.stem.rsplit('-', 1)[1]) - 1
    filtered = '-mono-' in photo.name
    mono += filtered
    assert photo.read_bytes() == source.jpeg(index, monochrome=filtered)
    probe = sp.check_output(['ffprobe', '-v', 'error', '-show_entries', 'stream=width,height,codec_name',
                             '-of', 'json', photo])
    jpg, = json.loads(probe)['streams']
    assert (jpg['codec_name'], jpg['width'], jpg['height']) == ('mjpeg', 1080, 1920)
    sp.run(['ffmpeg', '-v', 'error', '-xerror', '-threads', '1', '-i', photo, '-f', 'null', '-'],
           check=True, timeout=10)
assert mono == 1
print('PASS decoded', v[2], 'video', a[2], 'audio', len(photos), 'JPEG including one monochrome')
if not device:
    def failed_replay(*_):
        yield photos[0]
        raise single_take.ReplayError()

    with patch.object(single_take, 'save', failed_replay):
        app.finished(clip, None, True)
        wait_for(lambda: app.mode == 'idle', 5)
        assert not app.replay.get_visible() and app.replay.path is None
        assert 'Replay unavailable' in app.status.get_text()
        assert app.last_clip == clip and app.best.path == photos[0]
    print('PASS replay error cleared stale edit and kept video and photo')

    def partial(*_):
        yield photos[0]
        raise OSError('Disk full')

    with patch.object(single_take, 'save', partial):
        app.finished(clip, None, True)
        wait_for(lambda: app.mode == 'idle', 5)
        assert app.best.path == photos[0] and 'incomplete' in app.status.get_text()
    with patch.object(single_take, 'save', side_effect=ValueError('bad source')):
        app.finished(clip, None, True)
        wait_for(lambda: app.mode == 'idle', 5)
        assert not app.best.get_visible() and 'incomplete' in app.status.get_text()
    assert app.last_clip == clip and clip.exists()
    print('PASS partial and failed selection kept the clip')
app.window.destroy()
print('PASS Single Take', 'installed' if device else 'simulated')
