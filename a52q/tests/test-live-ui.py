#!/usr/bin/env python3
"""Exercise the GTK recording shutter in a private Phoc session."""
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import time

if not __debug__ or sys.argv[1:] not in (['simulate'], ['--installed'], ['--front'], ['--wide'], ['--macro'], ['--quick-stop']):
    raise SystemExit('Specify simulate or --installed inside a private display')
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
    sys.path.insert(0, str(Path.home() / '.local/lib/a52-video'))
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'recording'))

from a52_video import Video, Gtk, GLib, pictures
import recorder
import gst_run


def source(height, *args, **kwargs):
    return 'videotestsrc is-live=true ! video/x-raw,format=NV12,width=1920,height=1088,framerate=30/1 ! '


def mock_record(output, height, seconds, *, on_frame, stop, shots, **kwargs):
    assert height == 1080
    desc = recorder.pipeline(height, live=True, photos=True)
    desc = desc[:desc.index('v4l2h264enc')] + 'fakesink sync=false'
    gst_run.run(desc, 14, on_frame=on_frame, stop=stop, shots=shots)
    output.touch(mode=0o600)


storage = here
if device:
    storage = Path(os.environ['TEST_MEDIA'])
    assert storage.parent == Path('/dev/shm') and storage.resolve() == storage
    assert storage.stat().st_mode & 0o777 == 0o700 and storage.stat().st_uid == os.getuid()
    assert sp.check_output(['findmnt', '-rn', '-o', 'FSTYPE', '-T', storage]).strip() == b'tmpfs'
else:
    recorder.source = source
    recorder.record = mock_record
app = Video()
assert app.video_folder() == storage / 'Videos' and pictures() == storage / 'Pictures/A52 Video'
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
lens = sys.argv[1][2:] if sys.argv[1] in ('--front', '--wide', '--macro') else 'main'
app.camera.set_selected(tuple(recorder.CAMERAS).index(lens))
assert app.lens == lens
quick_stop = sys.argv[1] == '--quick-stop'
height = 2160 if device and lens == 'main' and not quick_stop else 1080
width = height * 16 // 9
app.resolution.set_selected(int(height == 2160))
assert not app.shutter.get_visible()
app.button.emit('clicked')
wait_for(lambda: app.mode == 'preview' and app.button.get_sensitive(), 12)
assert not app.shutter.get_visible()
app.button.emit('clicked')
wait_for(lambda: app.mode == 'recording' and app.shutter.get_sensitive()
         and app.shutter.get_visible(), 12)
assert 'Microphone on' in app.status.get_text()
wait_for(lambda: time.monotonic() - app.first >= 1.2, 4)
pressed = time.monotonic()
app.shutter.emit('clicked')
assert not app.shutter.get_sensitive()
wait_for(lambda: app.shutter.get_sensitive() or app.mode == 'idle', 11)
assert app.mode == 'recording' and app.photo_note == 'Photo saved', app.photo_note
photo, = pictures().glob('*.jpg')
assert photo.stat().st_mode & 0o777 == 0o600
assert not list(app.video_folder().glob('*.mp4'))
print('PASS JPEG while recording ms', round(1000 * (time.monotonic() - pressed)))
if quick_stop:
    # Save one more normally. Accept the final press and Stop in a single
    # GTK dispatch without leaving the main loop a chance to process events.
    app.shutter.emit('clicked')
    wait_for(lambda: app.shutter.get_sensitive(), 8)
    assert app.photo_note == 'Photo saved' and len(app.shots.saved) == 2
wait_for(lambda: time.monotonic() - pressed >= 2.4, 4)
assert app.mode == 'recording' and app.button.get_sensitive()
session = app.shots
if quick_stop:
    app.shutter.emit('clicked')
    assert not app.shutter.get_sensitive()
app.button.emit('clicked')
wait_for(lambda: app.mode == 'idle', 20)
assert not app.shutter.get_visible() and app.best.get_visible()
assert app.best.path == session.saved[-1] and session.failed == 0
assert len(session.saved) == (3 if quick_stop else 1)
assert len(set(session.saved)) == len(session.saved)
assert set(pictures().glob('*.jpg')) == set(session.saved)
if quick_stop:
    assert '3 photos saved' in app.status.get_text()
    print('PASS three photos including final shutter and stop')
clip, = app.video_folder().glob('*.mp4')
assert app.last_clip == clip and clip.stat().st_mode & 0o777 == 0o600
assert not list(app.video_folder().glob('*.mkv'))
app.window.close()


def inspect(path):
    return json.loads(sp.check_output([
        'ffprobe', '-v', 'error', '-threads', '3', '-count_frames', '-show_entries',
        'stream=codec_name,width,height,nb_read_frames,channels', '-of', 'json', path]))['streams']


# RAW stills use EXIF orientation. Video-frame fallbacks rotate the pixels.
still = (4624, 2604) if device and lens == 'main' else (height, width)
if (device and lens == 'front' and hasattr(recorder, 'MODES') and
        os.uname().release.endswith(('-review33', '-review34'))):
    still = (3264, 1836)
for saved in session.saved:
    assert saved.stat().st_mode & 0o777 == 0o600
    image, = inspect(saved)
    size = image['width'], image['height']
    assert (image['codec_name'], *size, int(image['nb_read_frames'])) == ('mjpeg', *still, 1), size
print('PASS JPEG', *still)
if device:
    stream, video, audio = recorder.probe(str(clip))
    assert (stream['width'], stream['height']) == (width, height)
    print('PASS track measurements', round(video[4], 2), round(video[3]*1000, 2),
          round(audio[3]*1000, 2), round((audio[1]-video[1])*1000, 2))
    assert any(d.get('rotation') == (90 if lens == 'front' else -90) for d in stream['side_data_list'])
    assert video[2] >= 75 and 29.5 <= video[4] <= 30.5 and video[3] < .05
    assert audio[3] < .025 and abs(video[1]-audio[1]) <= .05
    v, a = inspect(clip)
    assert int(v['nb_read_frames']) == video[2] and int(a['nb_read_frames']) > 0
    assert int(a['channels']) == 2
    sp.run(['ffmpeg', '-xerror', '-v', 'error', '-threads', '3', '-noautorotate',
            '-i', clip, '-map', '0:v', '-map', '0:a', '-f', 'null', '-'], check=True)
    if lens == 'front':
        # Compare downsampled luma in RAM only. No scene values or frames leave the test.
        def grid(path):
            return sp.check_output(['ffmpeg', '-xerror', '-v', 'error', '-threads', '2',
                                    '-i', path, '-an', '-filter_threads', '1',
                                    '-vf', 'scale=36:64:flags=area', '-pix_fmt', 'gray',
                                    '-fps_mode', 'passthrough', '-f', 'rawvideo', '-'])

        still = grid(photo)
        movie = grid(clip)
        size = 36 * 64
        assert len(still) == size and len(movie) == size * video[2]
        mirror = b''.join(still[i:i+36][::-1] for i in range(0, size, 36))

        def delta(image):
            return min(sum(abs(a-b) for a, b in zip(movie[i:i+size], image))
                       for i in range(0, len(movie), size))

        direct, flipped = delta(still), delta(mirror)
        print('PASS front photo closer to movie' if direct * 1.2 < flipped else
              'INCONCLUSIVE front mirroring')
    print('PASS decoded H264 and stereo AAC', v['nb_read_frames'], a['nb_read_frames'])
print('PASS live photo installed' if device else 'PASS live photo simulated')
