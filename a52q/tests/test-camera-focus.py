#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Two GTK processes under private Phoc. Only --installed opens real devices."""
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import time
import threading

if not __debug__ or sys.argv[1:] not in ([a] + suffix for a in ('no-seat', 'simulate', 'cancel', '--installed', '--installed-cancel')
                                         for suffix in ([], ['photo'], ['cover'])):
    raise SystemExit('Expected no-seat, simulate or --installed under the private session runner')
device = sys.argv[1] in ('--installed', '--installed-cancel')
cancel = sys.argv[1] in ('cancel', '--installed-cancel')
role = sys.argv[2] if len(sys.argv) > 2 else 'video'
here = Path.cwd()
assert os.getenv('WLR_BACKENDS') == 'headless' and os.getenv('GDK_BACKEND') == 'wayland'
assert os.environ['XDG_RUNTIME_DIR'] == str(here) and (here / 'wayland-0').is_socket()
assert os.environ['WAYLAND_DISPLAY'] in ('wayland-0', str(here / 'wayland-0'))
assert not (here / 'bus').exists()
if device:
    assert Path('/proc/device-tree/model').read_bytes() == b'Samsung Galaxy A52\0'
    assert here.is_relative_to(Path('/run/user') / str(os.getuid()))
    assert here.stat().st_mode & 0o777 == 0o700 and here == Path(os.environ['TMPDIR'])
    assert sp.check_output(['findmnt', '-rn', '-o', 'FSTYPE', '-T', here]).strip() == b'tmpfs'
    sys.path.insert(0, str(Path.home() / '.local/lib' / ('a52-video' if role == 'video' else 'a52-photo-ui')))
else:
    base = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(base / 'photos'), str(base / 'recording')]

import gi
gi.require_version('Gtk', '4.0')
from gi.repository import GLib, Gtk

def delay_setup(runner):
    # Widen only the interval between parse and PLAYING. The compositor
    # still has to trigger the application's own stop event.
    original_viewer, original_run = runner.viewer, runner.run
    ready = threading.Event()
    def viewer(*args):
        sink, refresh = original_viewer(*args)
        ready.set()
        if not app.stop.wait(12):
            raise TimeoutError('no stop while starting')
        return sink, refresh
    def run(*args, **kwargs):
        result = original_run(*args, **kwargs)
        cancelled.append(result is False)
        return result
    runner.viewer, runner.run = viewer, run
    return ready


def mic_state():
    # Keep PipeWire identifiers inside the observer.
    items = json.loads(sp.check_output(['pw-dump'], timeout=4))
    source, = [item['info'] for item in items if item['type'] == 'PipeWire:Interface:Node'
               and item['info']['props'].get('media.class') == 'Audio/Source'
               and item['info']['props'].get('node.name', '').startswith('alsa_input.')]
    return source['state']


def wait_for(predicate, seconds=10):
    until = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() >= until:
            raise TimeoutError(phase)
        yield


def spawn(which):
    global child
    child = sp.Popen([sys.executable, '-Bu', __file__, sys.argv[1], which])


def expect(message):
    if (here / message).exists():
        return True
    assert child.poll() is None, 'child stopped early'
    return False


def send(message):
    (here / message).touch(exist_ok=False)


def switch(app, which):
    global phase
    phase = 'giving focus to ' + which
    assert app.window.is_active() and app.window.get_mapped()
    stop = app.stop
    spawn(which)
    yield from wait_for(lambda: expect(which + '-active') and not app.window.is_active())
    assert app.window.get_mapped() and stop.is_set()
    assert app.mode in ('stopping', 'stop', 'idle')
    print('PASS', role, 'lost focus while mapped and requested stop')
    phase = role + ' release'
    yield from wait_for(lambda: app.mode == 'idle', 25)
    assert app.window.get_mapped() and not app.window.is_active()


def video(app):
    global phase
    phase = 'initial activation'
    yield from wait_for(lambda: app.window and app.window.is_active(), 5)
    if device:
        assert mic_state() == 'suspended'
    print('PASS activated Video')
    app.button.emit('clicked')
    phase = 'video preview'
    yield from wait_for(lambda: app.mode == 'preview' and app.button.get_sensitive())
    assert app.picture.get_paintable().get_width() == 288
    if cancel:
        ready = delay_setup(gst_run)
    app.button.emit('clicked')
    phase = 'live recording'
    if cancel:
        yield from wait_for(ready.is_set, 12)
        assert app.mode == 'recording' and app.first is None
    else:
        yield from wait_for(lambda: app.mode == 'recording' and app.first and time.monotonic() - app.first > 3, 15)
        if device:
            assert mic_state() == 'running'
            print('PASS desktop microphone active before switch')
    yield from switch(app, 'photo')
    assert app.picture.get_paintable() is None and app.inhibitor == 0
    if cancel:
        assert cancelled == [True] and not dest.exists() and not list(here.glob('*.mkv'))
        assert app.last_clip is None
        print('PASS cancelled before recording pipeline startup')
    else:
        assert app.last_clip == dest and dest.stat().st_mode & 0o777 == 0o600
        print('PASS automatic save')
    send('released')
    phase = 'return to video'
    yield from wait_for(lambda: child.poll() is not None, 35)
    assert child.returncode == 0
    yield from wait_for(app.window.is_active)
    assert app.mode == 'idle' and app.button.get_sensitive()
    assert app.picture.get_paintable() is None
    if device:
        phase = 'microphone suspend'
        until = time.monotonic() + 16
        while mic_state() != 'suspended':
            assert time.monotonic() < until
            wait = time.monotonic() + .6
            yield from wait_for(lambda: time.monotonic() >= wait)
        print('PASS desktop microphone suspended')
    print('PASS Video returned with camera off')


def photo(app):
    global phase
    phase = 'photo activation'
    yield from wait_for(lambda: app.window and app.window.is_active())
    send('photo-active')
    yield from wait_for(lambda: (here / 'released').exists(), 27)
    assert app.mode == 'idle' and app.window.is_active()
    if cancel:
        ready = delay_setup(a52_photo.gst_run)
    app.shutter.emit('clicked')
    phase = 'photo preview'
    if cancel:
        yield from wait_for(ready.is_set)
        assert app.mode == 'preview' and not app.fresh()
    else:
        yield from wait_for(lambda: app.mode == 'preview' and app.fresh())
        assert app.preview.get_paintable().get_width() == 360
        print('PASS Photo received preview after Video saved')
    yield from switch(app, 'cover')
    if cancel:
        assert cancelled == [True]
        print('PASS cancelled before photo preview startup')
    send('photo-released')
    yield from wait_for(lambda: child.poll() is not None)
    assert child.returncode == 0
    yield from wait_for(app.window.is_active)
    assert app.mode == 'idle' and app.preview.get_paintable() is None
    print('PASS Photo returned with camera off')


def cover(app):
    yield from wait_for(lambda: app.window and app.window.is_active())
    send('cover-active')
    yield from wait_for(lambda: (here / 'photo-released').exists(), 20)


def finish():
    global passed
    try:
        next(driver)
        return True
    except StopIteration:
        passed = True
    except Exception as exc:
        print('FAIL', role, phase, type(exc).__name__)
    if child and child.poll() is None:
        child.terminate()
    if app.window:
        app.window.close()
    else:
        app.quit()
    return False


def mock_source(*args, **kwargs):
    return 'videotestsrc is-live=true ! video/x-raw,format=NV12,width=640,height=360,framerate=30/1 ! '


def mock_record(output, *args, on_frame, stop, **kwargs):
    if gst_run.run(mock_source() + recorder.preview('main'), 15, stop=stop, on_frame=on_frame) is False:
        return False
    assert stop.is_set()
    output.touch(mode=0o600)


def decode():
    data = json.loads(sp.check_output(['ffprobe', '-v', 'error', '-threads', '2', '-count_frames',
        '-show_entries', 'stream=codec_name,width,height,channels,nb_frames,nb_read_frames,duration',
        '-of', 'json', dest], timeout=20))['streams']
    v, a = data
    assert (v['codec_name'], v['width'], v['height']) == ('h264', 1920, 1080)
    assert a['codec_name'] == 'aac' and a['channels'] == 2
    assert int(v['nb_frames']) == int(v['nb_read_frames']) >= 60
    assert int(a['nb_read_frames']) >= 80
    assert 2 < float(v['duration']) < 15
    sp.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-threads', '2', '-noautorotate',
            '-i', dest, '-map', '0:v', '-map', '0:a', '-fps_mode', 'passthrough',
            '-enc_time_base:v', 'demux', '-f', 'null', '-'], check=True, timeout=25)
    print('PASS decoded', v['nb_read_frames'], 'H264 frames and', a['nb_read_frames'], 'AAC frames')


child = None
cancelled = []
passed = False
phase = 'startup'
if role == 'video':
    import gst_run
    import recorder
    from a52_video import Video
    if not device:
        import white_balance
        white_balance.prepare = lambda: (None, [])
        recorder.source = mock_source
        recorder.record = mock_record
    app = Video()
    dest = here / 'switch.mp4'
    assert not dest.exists()
    app.video_folder = lambda: here
    app.destination = lambda: dest
    driver = video(app)
elif role == 'photo':
    import a52_photo
    if not device:
        a52_photo.viewfinder = lambda lens: (mock_source() + 'videoconvertscale ! '
            'video/x-raw,format=RGB,width=360,height=480 ! '
            'appsink name=view sync=false drop=true max-buffers=1 wait-on-eos=false')
    app = a52_photo.Photo()
    driver = photo(app)
else:
    app = Gtk.Application(application_id='org.example.Cover')
    app.window = None
    def activate(application):
        application.window = Gtk.ApplicationWindow(application=application)
        application.window.present()
    app.connect('activate', activate)
    driver = cover(app)
GLib.timeout_add(60, finish)
assert app.run([]) == 0 and passed
if role == 'video' and device and not cancel:
    decode()
