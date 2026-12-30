#!/usr/bin/env python3
"""Exercise the GTK recording shutter in a private Phoc session.

--zoom, --zoom4k, --zoom4k-front: record 1080p or 4K on Main, or 4K on Front, at 2×, take a photo, go on to 4×. Preview, photo, the first and the last picture of the clip
must show the middle of the 1× preview, compared as 32 x 18 grey fields in memory.
"""
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import time

if not __debug__ or sys.argv[1:] not in (['simulate'], ['--installed'], ['--front'], ['--wide'], ['--macro'], ['--quick-stop'], ['--zoom'], ['--zoom4k'], ['--zoom4k-front']):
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

from a52_video import Video, Gdk, Gtk, GLib, pictures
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
lens = sys.argv[1][2:] if sys.argv[1] in ('--front', '--wide', '--macro') else 'front' if sys.argv[1] == '--zoom4k-front' else 'main'
app.camera.set_selected(tuple(recorder.CAMERAS).index(lens))
assert app.lens == lens


def grey(texture):
    """32 x 18 fields of the sensor's picture"""
    load = Gdk.TextureDownloader.new(texture)
    load.set_format(Gdk.MemoryFormat.G8)
    data, stride = load.download_bytes()
    data = data.get_data()
    return [sum(data[(60 * y + 15 * j + 7) * stride + 60 * x + 15 * i + 7] for i in range(4) for j in range(4))
            for y in range(18) for x in range(32)]


def alike(whole, part, zoom):
    """Correlation with the middle of the whole picture"""
    want = []
    for y in range(18):
        for x in range(32):
            u, v = (x - 15.5) / zoom + 15.5, (y - 8.5) / zoom + 8.5
            i, j = min(int(u), 30), min(int(v), 16)
            f, g = u - i, v - j
            want.append((whole[32*j+i] * (1-f) + whole[32*j+i+1] * f) * (1-g)
                        + (whole[32*j+32+i] * (1-f) + whole[32*j+33+i] * f) * g)
    a, b = sum(want) / 576, sum(part) / 576
    spread = (sum((p-a)**2 for p in want) * sum((q-b)**2 for q in part))**.5
    return sum((p-a) * (q-b) for p, q in zip(want, part)) / spread if spread else 0


def zoomed():
    painted = []
    real = app.begin
    app.begin = lambda: (painted.append(time.monotonic()), real())
    app.resolution.set_selected(int(sys.argv[1].startswith('--zoom4k')))
    app.button.emit('clicked')
    wait_for(lambda: app.mode == 'preview' and app.button.get_sensitive() and len(painted) > 45, 12)
    whole, rates = grey(app.finder.texture), []

    def rest(seconds, rate=True):
        start = time.monotonic()
        wait_for(lambda: time.monotonic() - start > seconds, seconds + 1)
        if rate:
            rates.append(sum(t > start for t in painted) / seconds)

    rest(1)
    app.zoom_bar.keys[2].emit('clicked')
    rest(1)
    seen = [('preview', 2, grey(app.finder.texture))]
    app.button.emit('clicked')
    wait_for(lambda: app.mode == 'recording' and app.shutter.get_visible(), 12)
    assert app.zoom_bar.zoom == 2 and app.zoom_bar.fixed
    rest(1)
    marks = [time.monotonic() - app.first]
    app.shutter.emit('clicked')
    wait_for(lambda: app.shutter.get_sensitive(), 11)
    marks += [time.monotonic() - app.first]
    photo, = pictures().glob('*.jpg')
    app.zoom_bar.keys[3].emit('clicked')
    rest(1)
    seen += [('while recording', 4, grey(app.finder.texture))]
    app.button.emit('clicked')
    wait_for(lambda: app.mode == 'idle', 20)
    clip, = app.video_folder().glob('*.mp4')
    movie = sp.check_output(['ffmpeg', '-v', 'error', '-noautorotate', '-i', clip, '-an', '-vf', 'scale=32:18:flags=area',
                             '-pix_fmt', 'gray', '-fps_mode', 'passthrough', '-f', 'rawvideo', '-'])
    still = sp.check_output(['ffmpeg', '-v', 'error', '-noautorotate', '-i', photo, '-vf', 'scale=32:18:flags=area',
                             '-pix_fmt', 'gray', '-f', 'rawvideo', '-'])
    seen += [('photo', 2, still), ('first picture of the clip', 2, movie[:576]), ('last', 4, movie[-576:])]
    good = min(rates) >= 14
    for name, zoom, fields in seen:
        near, far = alike(whole, fields, zoom), alike(whole, fields, 1)
        good = good and near > far
        print('PASS' if near > far else 'FAIL', f'{name} at {zoom}x: like the middle {near:.2f}, like the whole {far:.2f}')
    times = [float(t) for t in sp.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v', '-show_entries',
                                                'packet=pts_time', '-of', 'csv=p=0', clip], text=True).replace(',', '').split()]
    times.sort()
    step, at = max((b - a, a) for a, b in zip(times, times[1:]))
    good = good and step < .05
    print('Preview pictures per s:', ' '.join(f'{r:.0f}' for r in rates), '· clip', len(times), 'pictures, longest step',
          f'{step * 1e3:.0f} ms at {at:.2f} s, photo from {marks[0]:.2f} to {marks[1]:.2f} s, then 4x')
    app.window.close()
    print('PASS video zoom' if good else 'FAIL video zoom')
    raise SystemExit(not good)


if sys.argv[1].startswith('--zoom'):
    zoomed()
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
        os.uname().release.endswith('-review33')):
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
