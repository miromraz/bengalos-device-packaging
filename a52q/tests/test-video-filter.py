"""test-video-filter.py APP OUT [main|front]: colour filters in A52 Video on the phone, changed while a recording runs"""
from pathlib import Path
import re
import subprocess
import sys
import time

app_dir, out = map(Path, sys.argv[1:3])
sys.path.insert(0, str(app_dir))
import filters
from a52_video import GLib, Gtk, Video

lens = sys.argv[3] if len(sys.argv) > 3 else 'main'
began, steps, spent, marks = time.monotonic(), [], [], []
work = filters.Film.__call__


def timed(film, *picture):
    start = time.monotonic()
    work(film, *picture)
    if film.look:
        spent.append(1000 * (time.monotonic() - start))


filters.Film.__call__ = timed


def colours(clip):
    """Brightness, both colour differences and how far these reach, twice per second of the clip"""
    text = subprocess.run(['ffmpeg', '-v', 'error', '-i', clip, '-vf', 'fps=2,scale=480:-2,signalstats,metadata=print:file=-',
                           '-f', 'null', '-'], capture_output=True, text=True, check=True).stdout
    values = {k: [float(v) for v in re.findall(rf'\.{k}=([\d.]+)', text)]
              for k in ('YAVG', 'UAVG', 'VAVG', 'UMIN', 'UMAX', 'VMIN', 'VMAX')}
    return [(y, u, v, max(u2 - u1, v2 - v1)) for y, u, v, u1, u2, v1, v2 in zip(*values.values())]


def drive():
    now = time.monotonic()
    try:
        assert now - began < 90, ('too long', steps, app.mode, app.status.get_text())
        if not app.window:
            return True
        names = [None, *filters.names()]
        if not steps:
            assert len(names) == 13 and app.filter.get_visible() and not app.strength.get_visible()
            app.camera.set_selected(('main', 'front').index(lens))
            app.button.emit('clicked')
            steps.append('open')
        elif app.first is None or app.mode not in ('preview', 'recording') and steps[-1] != 'stop':
            return True
        elif steps[-1] == 'open' and now - app.first > 2:
            app.filter.set_selected(names.index('Grayscale'))
            assert app.strength.get_visible()
            assert app.window.measure(Gtk.Orientation.HORIZONTAL, -1).minimum <= 360
            steps.append('preview')
            marks.append(now)
        elif steps[-1] == 'preview' and now - marks[-1] > 1.5:
            app.button.emit('clicked')
            steps.append('record')
        elif steps[-1] == 'record' and app.mode == 'recording' and now - app.first > 5:
            app.shutter.emit('clicked')
            steps.append('photo')
            marks.append(now)
        elif steps[-1] == 'photo' and now - marks[-1] > 3 and 'Saving' not in app.photo_note:
            app.filter.set_selected(0)
            steps.append('none')
            marks.append(now)
        elif steps[-1] == 'none' and now - marks[-1] > 3:
            app.filter.set_selected(names.index('Lolli'))
            steps.append('Lolli')
            marks.append(now)
        elif steps[-1] == 'Lolli' and now - marks[-1] > 3:
            app.strength.set_value(3)
            steps.append('weaker')
            marks.append(now)
        elif steps[-1] == 'weaker' and now - marks[-1] > 3:
            app.button.emit('clicked')
            steps.append('stop')
        elif steps[-1] == 'stop' and app.mode == 'idle':
            print(app.status.get_text().replace('\n', ' '))
            spent.sort()
            print(f'filter: {len(spent)} pictures, {spent[len(spent) // 2]:.1f} ms, longest {spent[-1]:.1f} ms')
            rows = colours(app.last_clip)
            print('brightness/blue/red/range', *('%.0f/%.0f/%.0f/%.0f' % row for row in rows))
            grey, plain = rows[2:9], rows[-14:-12]
            assert max(row[3] for row in grey) < 16 < min(row[3] for row in plain) and max(abs(a[0] - b[0]) for a in grey for b in grey) < 6, grey
            photo = next(out.rglob('*.jpg'))
            print('photo', *('%.0f/%.0f/%.0f/%.0f' % row for row in colours(photo)))
            assert colours(photo)[0][3] < 16
            print('PASS')
            app.window.close()
            return False
    except Exception as exc:
        print('FAIL', steps, type(exc).__name__, exc, flush=True)
        app.closing = True
        app.halt() if app.mode in ('preview', 'recording') else app.quit()
        return False
    return True


import a52_video
a52_video.pictures = lambda: out
Video.video_folder = lambda self: out
app = Video()
GLib.timeout_add(100, drive)
app.run([])
