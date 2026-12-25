"""Drive the actual GTK controls. Explicit --device permits one private capture."""
from pathlib import Path
import subprocess
import sys
import tempfile
import time

focus = sys.argv[1:] == ['--installed-focus']
hide = sys.argv[1:] == ['--installed-hide']
wb = sys.argv[1:] == ['--installed-wb']
installed = wb or hide or focus or sys.argv[1:] == ['--installed-1080']
base = Path.home() / '.local/lib/a52-video' if installed else Path(__file__).resolve().parents[1] / 'recording'
sys.path.insert(0, str(base))
from a52_video import Video, GLib, Gtk
import gst_run
import recorder

device = installed or sys.argv[1:] == ['--device']
assert device or len(sys.argv) == 1
started = time.monotonic()
steps = []


def mock_source(height, point=None):
    return 'videotestsrc is-live=true ! video/x-raw,format=NV12,width=640,height=360,framerate=30/1 ! '


def mock_record(output, height, seconds, *, on_frame, stop, point=None):
    assert height == 2160 and seconds == 60
    assert point == app.presets[-1]
    gst_run.run(mock_source(height) + recorder.PREVIEW, 12, on_frame=on_frame, stop=stop)
    assert stop.is_set()
    output.touch(mode=0o600)


def observe_controls(pipe, bind):
    """Check the accumulated libcamera metadata once frame delivery stops."""
    import ctypes as c
    g = c.CDLL('libgstreamer-1.0.so.0')
    ptr = c.c_void_p
    source = ptr(bind('bin_get_by_name', ptr, ptr, c.c_char_p)(pipe, b'rear'))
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
            app.resolution.set_selected(0 if installed and not (hide or focus) else 1)
            app.button.emit('clicked')
            steps.append('open')
        elif steps[-1] == 'open' and app.mode == 'preview' and app.button.get_sensitive():
            assert app.picture.get_paintable().get_width() == 288
            if wb or not device:
                assert len(app.presets) > 1 and app.balance.get_sensitive()
                app.balance.set_selected(len(app.presets) - 1)
                steps.append('white balance')
            else:
                app.button.emit('clicked')
                steps.append('record')
        elif steps[-1] == 'white balance' and app.mode == 'preview' and app.button.get_sensitive():
            assert app.balance.get_selected() == len(app.presets) - 1
            app.button.emit('clicked')
            steps.append('record')
        elif steps[-1] == 'record' and app.mode == 'recording' and app.first:
            if time.monotonic() - app.first > 3:
                assert app.picture.get_paintable().get_height() == 512
                assert not app.resolution.get_sensitive()
                if wb or not device:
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
            assert app.button.get_sensitive() and app.resolution.get_sensitive()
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
    if wb:
        matches = []
        run = gst_run.run
        gst_run.run = lambda *a, **kw: run(*a, **kw, after_eos=observe_controls)
    app = Video()
    app.destination = lambda: dest
    GLib.timeout_add(100, drive)
    assert app.run([]) == 0
    if installed and not (hide or focus or wb):
        assert steps[-1] == 'stop' and dest.stat().st_mode & 0o777 == 0o600
        assert app.mode == 'idle' and app.picture.get_paintable() is None
        steps.append('saved on close')
    else:
        assert steps[-1] == 'saved', steps
    if wb:
        print('Manual gains matched after auto preview, manual preview and recording', matches)
        assert len(matches) == 3 and all(matches[1:])
    if device:
        result = subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries',
                                         'stream=codec_name,width,height,channels,nb_frames:stream_side_data=rotation',
                                         '-of', 'csv=p=0', dest], text=True)
        print(result)
        assert ('1920,1080' if installed and not (hide or focus) else '3840,2160') in result and 'aac' in result and '-90' in result
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-threads', '4',
                        '-noautorotate', '-i', dest, '-fps_mode', 'passthrough',
                        '-enc_time_base:v', 'demux', '-f', 'null', '-'], check=True)
    print('PASS', steps, 'device' if device else 'simulated')
