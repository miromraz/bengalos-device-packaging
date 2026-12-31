"""test-video-lamp.py APP OUT [main|macro]: the lamp in A52 Video on the phone, for a dark room. It lights the LED for three seconds."""
from pathlib import Path
import re
import subprocess
import sys
import time

app_dir, out = map(Path, sys.argv[1:3])
sys.path.insert(0, str(app_dir))
import a52_video
from a52_video import GLib, Video

lens = sys.argv[3] if len(sys.argv) > 3 else 'main'
began, steps, marks = time.monotonic(), [], [0]
lamp = lambda: int(a52_video.LAMP.read_text())


def step(name):
    steps.append(name)
    marks.append(time.monotonic())


def drive():
    now = time.monotonic()
    try:
        assert now - began < 60, ('too long', steps, app.mode, app.status.get_text())
        if not app.window:
            return True
        if not steps:
            assert app.lamp.get_visible() and not lamp()
            app.camera.set_selected(('main', 'front', 'wide', 'macro').index(lens))
            app.button.emit('clicked')
            step('open')
        elif steps[-1] == 'stop':
            assert not lamp()
            if app.mode != 'idle':
                return True
            print(app.status.get_text().replace('\n', ' '))
            text = subprocess.run(['ffmpeg', '-v', 'error', '-i', app.last_clip, '-vf', 'fps=2,scale=270:480,signalstats,metadata=print:file=-',
                                   '-f', 'null', '-'], capture_output=True, text=True, check=True).stdout
            level = [float(v) for v in re.findall(r'\.YAVG=([\d.]+)', text)]
            print('brightness', *(f'{v:.0f}' for v in level))
            assert len(level) >= 11 and min(level[8:11]) > max(level[2:5]) + 10
            print('PASS')
            app.window.close()
            return False
        elif app.first is None or app.mode not in ('preview', 'recording'):
            return True
        elif steps[-1] == 'open' and now - app.first > 1:
            app.lamp.set_active(True)
            assert app.lamp.get_sensitive() and not lamp()      # not in the preview
            app.lamp.set_active(False)
            app.button.emit('clicked')
            step('record')
        elif steps[-1] == 'record' and app.mode == 'recording' and now - app.first > 3:
            assert not lamp()
            app.lamp.set_active(True)
            assert lamp() == 8
            step('lamp')
        elif steps[-1] == 'lamp' and now - marks[-1] > 3:
            app.button.emit('clicked')
            step('stop')
    except Exception as error:
        print('FAIL', steps, type(error).__name__, error, flush=True)
        app.closing = True
        app.halt() if app.mode in ('preview', 'recording') else app.quit()
        return False
    return True


a52_video.pictures = lambda: out
Video.video_folder = lambda self: out
app = Video()
GLib.timeout_add(50, drive)
app.run([])
