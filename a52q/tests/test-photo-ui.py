"""Use synthetic GStreamer frames unless explicitly testing installed hardware."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback

device = sys.argv[1:] == ['--installed']
if not __debug__ or not (device or len(sys.argv) == 1):
    raise SystemExit('Run without optimization and with no arguments or --installed')
if device:
    assert Path('/proc/device-tree/model').read_bytes() == b'Samsung Galaxy A52\0'
    tmp = Path(os.environ['TMPDIR']).resolve()
    assert tmp.is_relative_to(Path('/run/user') / str(os.getuid()))
    assert tmp.stat().st_mode & 0o777 == 0o700
    assert subprocess.check_output(['findmnt', '-rn', '-o', 'FSTYPE', '-T', tmp]).strip() == b'tmpfs'

base = Path.home() / '.local/lib/a52-photo-ui'
sys.path.insert(0, str(base))
import a52_photo as photo

real_view = photo.viewfinder
real_save = photo.save
seen, saved, steps = [], [], []
app = photo.Photo()
started = time.monotonic()


def preview(lens):
    seen.append(lens)
    pipe = real_view(lens)
    assert 'pulsesrc' not in pipe
    assert ('video-direction=horiz' in pipe) == (lens == 'front')
    if device:
        return pipe
    return 'videotestsrc is-live=true ! ' + pipe.split('!', 1)[1]


def capture(lens):
    saved.append(lens)
    if device:
        output = real_save(lens)
        assert output.parent == folder
        assert output.stat().st_mode & 0o777 == 0o600
        dims = subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries',
                                        'stream=width,height', '-of', 'csv=p=0', output],
                                       text=True, timeout=12).strip()
        assert dims == '6528,4896', dims
        print('Front JPEG', dims, 'mode 0600')
        return output
    return folder / 'synthetic.jpg'


def drive():
    try:
        if time.monotonic() - started > (105 if device else 22):
            raise TimeoutError(steps)
        if not app.window or not app.window.get_mapped():
            return True
        if not steps:
            # No input seat on a dedicated headless compositor. Simulate only
            # activation, never the shutter, camera or pipeline on the A52.
            if not app.window.is_active():
                if device:
                    assert os.environ.get('WLR_BACKENDS') == 'headless'
                print('Simulating focus on mapped window')
                app.window.is_active = lambda: True
            assert not seen and not saved
            app.shutter.emit('clicked')
            assert not app.shutter.get_sensitive()
            steps.append('open')
        elif app.mode == 'preview' and app.fresh():
            frame = app.preview.get_paintable()
            assert (frame.get_intrinsic_width(), frame.get_intrinsic_height()) == (360, 480)
            assert app.shutter.get_sensitive()
            if steps[-1] == 'open':
                app.lens.set_selected(1)
                steps.append('switch')
            elif steps[-1] == 'switch':
                assert seen == ['main', 'front'] and app.camera == 'front'
                app.shutter.emit('clicked')
                app.shutter.emit('clicked')
                assert not app.shutter.get_sensitive()
                if not device:
                    app.hidden()
                    steps.append('cancel')
                else:
                    steps.append('save')
            elif steps[-1] == 'retry':
                app.shutter.emit('clicked')
                steps.append('save')
        elif app.mode == 'idle':
            if steps[-1] == 'cancel':
                assert not saved and app.preview.get_paintable() is None
                app.shutter.emit('clicked')
                steps.append('retry')
            else:
                assert steps[-1] == 'save' and saved == ['front'], app.status.get_text()
                assert app.status.get_text().startswith('Saved in ')
                assert app.shutter.get_sensitive() and app.lens.get_sensitive()
                assert app.preview.get_paintable() is None
                steps.append('done')
                app.window.close()
                return False
    except Exception:
        traceback.print_exc()
        app.quit()
        return False
    return True


with tempfile.TemporaryDirectory() as work:
    folder = Path(work)
    photo.pictures = lambda: folder
    photo.viewfinder = preview
    photo.save = capture
    photo.GLib.timeout_add(70, drive)
    assert app.run([]) == 0
    assert steps[-1:] == ['done'], steps
    print('PASS', steps, seen, saved)
