"""
test-video-beauty.py APP OUT PICTURE [main|front]: smoother skin in A52 Video on the phone, changed while a recording runs.
The upright PICTURE of a face takes the place of the camera's pictures.
"""
import mmap
from pathlib import Path
import re
import subprocess
import sys
import time

app_dir, out, face = map(Path, sys.argv[1:4])
sys.path.insert(0, str(app_dir))
import a52_video
import beauty
from a52_video import GLib, Video

lens = sys.argv[4] if len(sys.argv) > 4 else 'main'
began, steps, spent, marks = time.monotonic(), [], [], []
W, H = 1920, 1088       # the recorder leaves the last eight rows out
seen = subprocess.run(['ffmpeg', '-v', 'error', '-i', face, '-frames:v', '1', '-vf',
                       f'scale={H}:{W}:force_original_aspect_ratio=increase,crop={H}:{W},transpose={"clock" if lens == "front" else "cclock"}',
                       '-pix_fmt', 'nv12', '-f', 'rawvideo', '-'], capture_output=True, check=True).stdout


def work(film, file, width, height, luma, luma_row, chroma, chroma_row, real=beauty.Film.__call__):
    assert (width, height, luma_row, chroma_row) == (W, H, W, W)
    with mmap.mmap(file, chroma + W * H // 2) as picture:
        picture[luma:luma + W * H], picture[chroma:] = seen[:W * H], seen[W * H:]
    start = time.monotonic()
    real(film, file, width, height, luma, luma_row, chroma, chroma_row)
    if film.level:
        assert not film.live.off
        spent.append(1000 * (time.monotonic() - start))


beauty.Film.__call__ = work


def detail(source):
    """The mean strength of the edges in the middle, twice per second of a clip"""
    text = subprocess.run(['ffmpeg', '-v', 'error', '-i', source, '-vf',
                           'fps=2,scale=1080:1920,crop=540:800,format=gray,sobel,signalstats,metadata=print:file=-', '-f', 'null', '-'],
                          capture_output=True, text=True, check=True).stdout
    return [float(v) for v in re.findall(r'\.YAVG=([\d.]+)', text)]


def drive():
    now = time.monotonic()
    try:
        assert now - began < 80, ('too long', steps, app.mode, app.status.get_text())
        if not app.window:
            return True
        if not steps:
            assert app.face.get_visible() and app.skin.get_value() == 0
            app.camera.set_selected(('main', 'front').index(lens))
            app.button.emit('clicked')
            steps.append('open')
        elif app.first is None or app.mode not in ('preview', 'recording') and steps[-1] != 'stop':
            return True
        elif steps[-1] == 'open' and now - app.first > 1:
            app.button.emit('clicked')
            steps.append('record')
        elif steps[-1] == 'record' and app.mode == 'recording' and now - app.first > 4:
            app.skin.set_value(8)
            assert app.film.level == 8
            steps.append('smooth')
            marks.append(now)
        elif steps[-1] == 'smooth' and now - marks[-1] > 1.5:
            app.shutter.emit('clicked')
            steps.append('photo')
            marks.append(now)
        elif steps[-1] == 'photo' and now - marks[-1] > 2.5 and 'Saving' not in app.photo_note:
            app.button.emit('clicked')
            steps.append('stop')
        elif steps[-1] == 'stop' and app.mode == 'idle':
            print(app.status.get_text().replace('\n', ' '))
            spent.sort()
            print(f'{len(spent)} pictures, {spent[len(spent) // 2]:.1f} ms each, longest {spent[-1]:.1f} ms')
            times = [float(v) for v in subprocess.run(
                ['ffprobe', '-v', 'error', '-select_streams', 'v', '-show_entries', 'packet=pts_time', '-of', 'csv=p=0', app.last_clip],
                capture_output=True, text=True, check=True).stdout.split()]
            times.sort()
            gap = max(b - a for a, b in zip(times, times[1:]))
            rows = detail(app.last_clip)
            print(f'{len(times)} in the clip, longest gap {gap * 1000:.0f} ms, detail', *('%.2f' % v for v in rows))
            assert gap < .05 and max(rows[-4:-1]) < .97 * min(rows[2:6])
            print('photo', next(out.rglob('*.jpg')).stat().st_size, 'bytes')
            print('PASS')
            app.window.close()
            return False
    except Exception as exc:
        print('FAIL', steps, type(exc).__name__, exc, flush=True)
        app.closing = True
        app.halt() if app.mode in ('preview', 'recording') else app.quit()
        return False
    return True


a52_video.pictures = lambda: out
Video.video_folder = lambda self: out
app = Video()
GLib.timeout_add(100, drive)
app.run([])
