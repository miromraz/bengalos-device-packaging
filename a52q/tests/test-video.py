"""Drive the actual GTK controls. Explicit --device permits one private capture."""
from pathlib import Path
import subprocess
import sys
import tempfile
import time

focus = sys.argv[1:] == ['--installed-focus']
hide = sys.argv[1:] == ['--installed-hide']
installed = hide or focus or sys.argv[1:] == ['--installed-1080']
base = Path.home() / '.local/lib/a52-video' if installed else Path(__file__).resolve().parents[1] / 'recording'
sys.path.insert(0, str(base))
from a52_video import Video, GLib, Gtk
import gst_run
import recorder

device = installed or sys.argv[1:] == ['--device']
assert device or len(sys.argv) == 1
started = time.monotonic()
steps = []


def mock_source(height):
    return 'videotestsrc is-live=true ! video/x-raw,format=NV12,width=640,height=360,framerate=30/1 ! '


def mock_record(output, height, seconds, *, on_frame, stop):
    assert height == 2160 and seconds == 60
    gst_run.run(mock_source(height) + recorder.PREVIEW, 12, on_frame=on_frame, stop=stop)
    assert stop.is_set()
    output.touch(mode=0o600)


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
            app.button.emit('clicked')
            steps.append('record')
        elif steps[-1] == 'record' and app.mode == 'recording' and app.first:
            if time.monotonic() - app.first > 3:
                assert app.picture.get_paintable().get_height() == 512
                assert not app.resolution.get_sensitive()
                if hide:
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
    app = Video()
    app.destination = lambda: dest
    GLib.timeout_add(100, drive)
    assert app.run([]) == 0
    if installed and not (hide or focus):
        assert steps[-1] == 'stop' and dest.stat().st_mode & 0o777 == 0o600
        assert app.mode == 'idle' and app.picture.get_paintable() is None
        steps.append('saved on close')
    else:
        assert steps[-1] == 'saved', steps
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
