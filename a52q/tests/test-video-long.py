"""test-video-long.py APP OUT [SECONDS [SIZE]]: a recording of more than a minute with A52 Video on the phone, with grid lines and level. SIZE as in the app: 1080p, 4K, 1080p60."""
from pathlib import Path
import json
import subprocess
import sys
import time

app_dir, out = map(Path, sys.argv[1:3])
sys.path.insert(0, str(app_dir))
import a52_video
from a52_video import GLib, Video

seconds, size = int((sys.argv[3:] or [75])[0]), (sys.argv[4:] or ['1080p'])[0]
began, steps, marks = time.monotonic(), [], [0]
memory = lambda: int(Path('/proc/self/statm').read_text().split()[1]) * 4 // 1024


def step(name):
    steps.append(name)
    marks.append(time.monotonic())


def check(clip):
    data = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries',
        'packet=stream_index,pts_time,duration_time:stream=codec_type,codec_name,width,height', '-of', 'json', clip]))
    ends = []
    for index, stream in enumerate(data['streams']):
        pts = sorted(float(p['pts_time']) for p in data['packets'] if p['stream_index'] == index)
        gaps = [b - a for a, b in zip(pts, pts[1:])]
        ends.append(pts[-1])
        print(stream['codec_name'], stream.get('width', ''), stream.get('height', ''), f'{len(pts)} in {pts[-1]:.2f} s,',
              f'{(len(pts) - 1) / (pts[-1] - pts[0]):.3f} a second, longest step {max(gaps) * 1000:.0f} ms')
        assert max(gaps) < .11, 'pictures or sound missing'
    print(f'{clip.stat().st_size / 1e6:.0f} MB')
    assert abs(ends[0] - seconds) < 3 and max(ends) - min(ends) < .06, ends


def drive():
    now = time.monotonic()
    try:
        assert now - began < seconds * 1.5 + 60, ('too long', steps, app.mode, app.status.get_text())
        if not app.window:
            return True
        if not steps:
            app.camera.set_selected(0)
            rows = app.resolution.get_model()
            app.resolution.set_selected([rows.get_string(i).split(' ')[0] for i in range(len(rows))].index(size))
            app.button.emit('clicked')
            step('open')
        elif steps[-1] == 'stop':
            if app.mode != 'idle':
                return True
            print(app.resolution.get_selected_item().get_string(), app.status.get_text().replace('\n', ' '),
                  f'ready {now - marks[-1]:.1f} s after stop, memory {steps[-2]} to {memory()} MB')
            check(app.last_clip)
            assert not app.level.sensor
            print('PASS')
            app.window.close()
            return False
        elif app.first is None or app.mode not in ('preview', 'recording'):
            return True
        elif steps[-1] == 'open' and now - app.first > 1:
            app.button.emit('clicked')
            step('record')
        elif steps[-1] == 'record' and app.mode == 'recording' and now - app.first > 5:
            step(memory())
            assert app.finder.grid and app.level.place, 'no level'
            print('level', [round(v, 2) for v in app.level.place], app.level.line, app.level.disc)
        elif app.mode == 'recording' and now - app.first >= seconds:
            app.button.emit('clicked')
            step('stop')
    except Exception as error:
        print('FAIL', steps, type(error).__name__, error, flush=True)
        app.closing = True
        app.halt() if app.mode in ('preview', 'recording') else app.quit()
        return False
    return True


a52_video.pictures = lambda: out
a52_video.photo_option = lambda name, usual=False: name == 'grid'
Video.video_folder = lambda self: out
app = Video()
GLib.timeout_add(50, drive)
app.run([])
