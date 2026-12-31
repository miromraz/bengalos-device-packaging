"""test-video-palm.py APP OUT PICTURE: an open palm in front of A52 Video's selfie camera on the phone. PICTURE shows one, upright."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import time

app_dir, out, palm = map(Path, sys.argv[1:4])
sys.path.insert(0, str(app_dir))
os.environ['XDG_CONFIG_HOME'] = tempfile.mkdtemp(dir=out)
import a52_video
from a52_video import GLib, Video, finder

W, H, ROWS = 1920, 1080, 1088
hand = subprocess.run(['ffmpeg', '-v', 'error', '-i', palm, '-frames:v', '1', '-vf',
                       f'scale={H}:{W}:force_original_aspect_ratio=increase,crop={H}:{W},transpose=clock,pad={W}:{ROWS}', '-pix_fmt', 'nv12', '-f', 'rawvideo', '-'],
                      capture_output=True, check=True).stdout
real, empty = finder.read, b'\x80' * len(hand)
shown, looks, times = [empty], [], []


def read(fd, height, planes):
    start = time.monotonic()
    real(fd, height, planes)
    looks.append(time.monotonic() - start)
    assert height == ROWS and list(planes) == [0, W, W * ROWS, W], (height, planes)
    return shown[0]


finder.read = read
steps, began = [], time.monotonic()


def drive():
    now = time.monotonic()
    step = steps[-1] if steps else None
    try:
        assert now - began < 60, ('too long', steps, app.mode, app.status.get_text())
        if not app.window or step not in (None, 'end') and app.first is None:
            return True
        if step is None:
            app.camera.set_selected(1)
            app.button.emit('clicked')
            steps.append('open')
        elif step == 'open' and app.mode == 'preview' and now - app.first > 3:
            assert app.lens == 'front' and not app.timer and len(looks) > 10, (app.lens, len(looks))
            shown[0] = hand
            times.append(now)
            steps.append('palm')
        elif step == 'palm' and app.timer and len(times) == 1:
            times.append(now)
            assert app.button.get_label() == '2'
        elif step == 'palm' and app.mode == 'recording' and now - app.first > 2:
            count = len(looks)
            times.append(app.first)
            steps.append(count)
            app.button.emit('clicked')
            shown[0] = empty
        elif type(step) is int and (app.last_clip and app.last_clip.exists()) and app.mode in ('idle', 'preview'):
            print(f'palm seen after {times[1] - times[0]:.2f} s, recording {times[2] - times[1]:.2f} s later, '
                  f'a look takes {sorted(looks)[len(looks) // 2] * 1e3:.1f} ms of the camera thread')
            print('PASS')
            steps.append('end')
            app.closing = True
            app.window.close()
            return False
    except Exception as error:
        print('FAIL', steps, type(error).__name__, error, flush=True)
        app.closing = True
        app.halt() if app.mode in ('preview', 'recording') else app.quit()
        return False
    return True


Video.video_folder = lambda self: out
app = Video()
GLib.timeout_add(50, drive)
app.run([])
