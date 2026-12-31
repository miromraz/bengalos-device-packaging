"""Drive the actual GTK controls. Explicit --device permits one private capture."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

night = sys.argv[1:] in (['--installed-night-hyperlapse'], ['--simulate-night-hyperlapse'])
automatic = sys.argv[1:] in (['--installed-auto-hyperlapse'], ['--simulate-auto-hyperlapse'])
lapse = 'x4' if sys.argv[1:] in (['--installed-hyperlapse'], ['--simulate-hyperlapse']) else False
if automatic or night:
    lapse = 'night' if night else 'auto'
gyro = bool(lapse) or sys.argv[1:] in (['--installed-gyro'], ['--simulate-gyro'])
focus = sys.argv[1:] == ['--installed-focus']
hide = sys.argv[1:] == ['--installed-hide']
wb = sys.argv[1:] == ['--installed-wb']
steady = sys.argv[1:] == ['--installed-steady']
lens = 'wide' if steady else None
if sys.argv[1:2] in (['--installed-lens'], ['--simulate-lens']):
    if len(sys.argv) != 3 or sys.argv[2] not in ('front', 'wide', 'macro'):
        raise SystemExit('Choose front, wide or macro')
    lens = sys.argv[2]
installed = (sys.argv[1:] in (['--installed-night-hyperlapse'], ['--installed-auto-hyperlapse'],
                              ['--installed-gyro'], ['--installed-hyperlapse'], ['--installed-1080'])
             or sys.argv[1:2] == ['--installed-lens'] or wb or hide or focus or steady)
base = Path.home() / '.local/lib/a52-video' if installed else Path(__file__).resolve().parents[1] / 'recording'
sys.path.insert(0, str(base))
from a52_video import Video, GLib, Gtk
import gst_run
import recorder

device = installed or sys.argv[1:] == ['--device']
if not __debug__ or not (device or gyro or lens or len(sys.argv) == 1):
    raise SystemExit('Unexpected arguments or disabled assertions')
started = time.monotonic()
steps = []


def mock_source(height, point=None, *, camera='main'):
    if camera != 'main':
        assert point is None and height == 1080
    return 'videotestsrc is-live=true ! video/x-raw,format=NV12,width=640,height=360,framerate=30/1 ! '


def mock_record(output, height, seconds, *, on_frame, stop, point=None, camera='main', stabilize=False, hyperlapse=False, shots=None, fps=None, hevc=False):
    assert fps is None
    assert seconds is None and stabilize == gyro and hyperlapse == lapse
    if stabilize:
        assert (height, point, camera) == (1080, None, 'main')
        on_frame(bytes(144 * 256 * 3))
        assert stop.wait(10)
        output.touch(mode=0o600)
        return
    assert (height, point, camera) == ((1080, None, lens) if lens else (2160, app.presets[-1], 'main'))
    gst_run.run(mock_source(height) + recorder.preview(camera), 12, on_frame=on_frame, stop=stop)
    assert stop.is_set()
    output.touch(mode=0o600)


def observe_controls(pipe, bind):
    """Check the accumulated libcamera metadata once frame delivery stops."""
    import ctypes as c
    g = c.CDLL('libgstreamer-1.0.so.0')
    ptr = c.c_void_p
    source = ptr(bind('bin_get_by_name', ptr, ptr, c.c_char_p)(pipe, b'main'))
    assert source
    gains = c.create_string_buffer(24)  # GValue on aarch64
    exposure = c.c_int()
    g.gst_value_array_get_type.restype = c.c_size_t
    g.gst_value_array_get_value.restype = ptr
    g.g_value_get_float.restype = c.c_float
    g.g_value_init(gains, c.c_size_t(g.gst_value_array_get_type()))
    try:
        g.g_object_get(source, b'exposure-time', c.byref(exposure), ptr())
        g.g_object_get_property(source, b'colour-gains', gains)
        assert exposure.value > 0 and g.gst_value_array_get_size(gains) == 2
        pair = [g.g_value_get_float(ptr(g.gst_value_array_get_value(gains, i))) for i in (0, 1)]
        matches.append(all(abs(a-b) < .00001 for a, b in zip(pair, app.presets[-1][1:])))
    finally:
        g.g_value_unset(gains)
        g.gst_object_unref(source)


def observe_camera(pipe, bind):
    import ctypes as c
    ptr = c.c_void_p
    g = c.CDLL('libgstreamer-1.0.so.0')
    name = 'main' if not cameras else lens
    source = ptr(bind('bin_get_by_name', ptr, ptr, c.c_char_p)(pipe, name.encode()))
    assert source
    camera = c.c_char_p()
    try:
        g.g_object_get(source, b'camera-name', c.byref(camera), ptr())
        assert camera.value.decode() == '/base/soc@0/' + recorder.CAMERAS[name][1]
        cameras.append(name)
    finally:
        g.g_free(camera)
        g.gst_object_unref(source)


def drive():
    try:
        if time.monotonic() - started > 35:
            raise TimeoutError(steps)
        if not app.window:
            return True
        if not steps:
            if focus and not app.window.is_active():
                if time.monotonic() - started > 5:
                    raise RuntimeError('No focus from compositor')
                return True
            app.resolution.set_selected(0 if installed and not (hide or focus or lens) else 1)
            if gyro:
                if not device:
                    app.balance.set_selected(1)
                app.resolution.set_selected({mode: n for n, mode in app.lapse_modes.items()}[lapse] if lapse else 2)
                assert app.hyperlapse == lapse
                assert app.gyro and not app.balance.get_sensitive() and not app.balance.get_selected()
            if lens and not steady and len(app.presets) > 1:
                app.balance.set_selected(len(app.presets) - 1)
            app.button.emit('clicked')
            steps.append('open')
        elif steps[-1] == 'open' and app.mode == 'preview' and app.button.get_sensitive():
            assert app.picture.get_paintable().get_width() == 288
            if lens:
                assert app.camera.get_sensitive() and app.resolution.get_selected() == 1
                app.camera.set_selected(tuple(recorder.CAMERAS).index(lens))
                assert not app.camera.get_sensitive()
                steps.append(lens)
            elif wb or (not device and not gyro):
                assert len(app.presets) > 1 and app.balance.get_sensitive()
                app.balance.set_selected(len(app.presets) - 1)
                steps.append('white balance')
            else:
                app.button.emit('clicked')
                steps.append('record')
        elif lens and steps[-1] == lens and app.mode == 'preview' and app.button.get_sensitive():
            assert app.lens == lens and app.camera.get_sensitive()
            assert not app.balance_row.get_visible() and not app.balance.get_sensitive()
            assert app.resolution.get_sensitive() == (lens != 'macro') and app.resolution.get_selected() == 0
            assert app.picture.get_paintable().get_width() == 288
            if steady:
                app.resolution.set_selected(app.gyro_index)
                assert app.gyro and not app.hyperlapse and app.mode == 'preview'
                assert app.resolution.get_selected_item().get_string() == 'Steady'
                assert 'Super Steady' in app.status.get_text()
            app.button.emit('clicked')
            steps.append('record')
        elif steps[-1] == 'white balance' and app.mode == 'preview' and app.button.get_sensitive():
            assert app.balance.get_selected() == len(app.presets) - 1
            app.button.emit('clicked')
            steps.append('record')
        elif steps[-1] == 'record' and app.mode == 'recording' and app.first:
            if time.monotonic() - app.first > (8 if lapse else 3):
                if lapse:
                    if night:
                        assert 'Night Hyperlapse' in app.status.get_text()
                    if automatic:
                        assert 'Auto Hyperlapse' in app.status.get_text()
                    assert 'Silent' in app.status.get_text()
                    assert app.window.measure(Gtk.Orientation.HORIZONTAL, -1).minimum <= 360
                assert app.picture.get_paintable().get_height() == (256 if gyro or steady else 512)
                assert not app.resolution.get_sensitive()
                assert not app.camera.get_sensitive()
                if wb or lens or gyro or not device:
                    assert not app.balance.get_sensitive()
                    app.button.emit('clicked')
                elif hide:
                    app.window.set_visible(False)
                elif focus:
                    assert app.window.is_active(), 'Compositor did not activate camera window'
                    app.other = Gtk.ApplicationWindow(application=app, title='Focus test')
                    app.other.present()
                elif installed:
                    app.window.close()
                else:
                    app.button.emit('clicked')
                steps.append('stop')
        elif app.mode == 'idle':
            assert steps[-1] == 'stop' and dest.exists(), app.status.get_text()
            assert dest.stat().st_mode & 0o777 == 0o600
            assert app.picture.get_paintable() is None
            assert app.button.get_sensitive() and app.camera.get_sensitive()
            assert app.resolution.get_sensitive() == (lens != 'macro')
            if lens:
                app.camera.set_selected(0)
                assert app.resolution.get_sensitive() and app.balance.get_sensitive()
            if hide:
                assert not app.window.get_mapped()
                app.window.present()
            if focus:
                assert not app.window.is_active()
                app.other.close()
            steps.append('saved')
            app.window.close()
            return False
    except Exception as exc:
        print(type(exc).__name__, str(exc), flush=True)
        if hasattr(app, 'other'):
            app.other.close()
        app.window.close()
        return False
    return True


with tempfile.TemporaryDirectory() as tmp:
    dest = Path(tmp) / 'test.mp4'
    if not device:
        recorder.source = mock_source
        recorder.record = mock_record
        import white_balance
        white_balance.prepare = lambda: (None, [[3000, 1.0, 2.0], [6000, 2.0, 1.0]])
    if device and lens:
        cameras = []
        run = gst_run.run
        gst_run.run = lambda *a, **kw: run(*a, **kw, after_eos=observe_camera)
    if wb:
        matches = []
        run = gst_run.run
        gst_run.run = lambda *a, **kw: run(*a, **kw, after_eos=observe_controls)
    if gyro and not device:
        import gyro_record
        gyro_record.available = lambda camera='main': camera == 'main'
        gyro_record.hyperlapse_available = lambda: bool(lapse)
        gyro_record.auto_available = lambda: automatic or night
        gyro_record.night_available = lambda: night
    app = Video()
    app.video_folder = lambda: Path(tmp)
    app.destination = lambda: dest
    GLib.timeout_add(100, drive)
    assert app.run([]) == 0
    if installed and not (hide or focus or wb or lens or gyro):
        assert steps[-1] == 'stop' and dest.stat().st_mode & 0o777 == 0o600
        assert app.mode == 'idle' and app.picture.get_paintable() is None
        steps.append('saved on close')
    else:
        assert steps[-1] == 'saved', steps
    if wb:
        print('Manual gains matched after auto preview, manual preview and recording', matches)
        assert len(matches) == 3 and all(matches[1:])
    if device:
        if lens:
            assert cameras == ['main', lens] + [lens] * (not steady), cameras
            print('Source sequence', cameras)
        result = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries',
                                         'stream=codec_name,width,height,channels,nb_frames:stream_side_data=rotation',
                                         '-of', 'json', dest]))
        if lapse:
            video, = result['streams']
            assert app.last_clip == dest and app.review.get_visible()
            assert (18 if automatic else 55) <= int(video['nb_frames']) <= 80
        else:
            video, audio = result['streams']
            assert audio['codec_name'] == 'aac' and audio['channels'] == 2
        rotation = video['side_data_list'][0]['rotation']
        print('MP4', video['width'], video['height'], rotation, 'silent' if lapse else audio['channels'])
        assert (video['width'], video['height']) == ((1920, 1080) if installed and not (hide or focus) else (3840, 2160))
        assert video['codec_name'] == 'h264'
        assert rotation == (90 if lens == 'front' else -90)
        filters = ['-vf', 'signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-'] if night else []
        report = subprocess.check_output([
            'ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-threads', '2',
            '-noautorotate', '-i', dest, *filters, '-fps_mode', 'passthrough',
            '-enc_time_base:v', 'demux', '-f', 'null', '-'], text=True)
        if night:
            levels = [float(line.split('=')[1]) for line in report.splitlines()
                      if line.startswith('lavfi.signalstats.YAVG=')]
            assert len(levels) == int(video['nb_frames']) and all(0 <= y <= 255 for y in levels)
            print('Night Hyperlapse decoded mean Y', round(sum(levels) / len(levels), 2))
    print('PASS', steps, 'device' if device else 'simulated')
