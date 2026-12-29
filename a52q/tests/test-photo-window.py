"""Drive the installed A52 Photo window with the real camera, inside a private headless compositor.

main: Photo twice without reopening, Night, HDR, Pro, then close right after the shutter.
other: Front, Ultra-wide and Macro.
portrait: Portrait in the middle, at a touched point, then Photo.
front: Front Portrait, then Front. Without a face in view the first must say so and stay plain.
A52_FACE, a file with an upright 360x480 RGB portrait, goes to the live blur instead of the camera's preview, for the rear
followed by the rows of the depth camera. Its background must then change.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

if sys.argv[1:] not in (['main'], ['other'], ['portrait'], ['front']):
    raise SystemExit('usage: test-photo-window.py main|other|portrait|front')
assert Path('/proc/device-tree/model').read_bytes() == b'Samsung Galaxy A52\0'
assert os.environ['WLR_BACKENDS'] == 'headless' and os.environ['GDK_BACKEND'] == 'wayland'
tmp = Path(os.environ['XDG_RUNTIME_DIR']).resolve()
assert tmp.is_relative_to(Path('/run/user') / str(os.getuid()))
sys.path.insert(0, str(Path.home() / '.local/lib/a52-photo-ui'))
import a52_photo as photo

SIZE = {'photo': '4624,3468', 'night': '4624,3468', 'hdr': '4624,3468', 'pro': '4624,3468',
        'portrait': '4624,3468'}
OTHER = {'front': '3264,2448', 'wide': '4000,3000', 'macro': '2576,1932'}
main = sys.argv[1] == 'main'
plan = [('main', m) for m in ('photo', 'photo', 'night', 'hdr', 'pro', 'photo')] if main else \
    [('front', 'photo'), ('wide', None), ('macro', None)]
if sys.argv[1] == 'portrait':
    plan = [('main', 'portrait'), ('main', 'portrait'), ('main', 'photo')]
if sys.argv[1] == 'front':
    plan = [('front', 'portrait'), ('front', 'photo')]
index = {(lens, mode): i for i, (_, lens, mode) in enumerate(photo.CHOICES)}
app = photo.Photo()
results, frames, started = [], [], time.monotonic()
shot = None
opened = 0


def update(pixels, real=app.update):
    frames.append(time.monotonic())
    real(pixels)


app.update = update
face = os.environ.get('A52_FACE')
face = Path(face).read_bytes() if face else None
took, changed, levels, before = [], [], [], [None, None]


def live(self, head, pixels, real=photo.portrait.Live.__call__):
    start = time.monotonic()
    before.append(face[:len(pixels)] if face else pixels)
    if face and self.fds:
        os.pwrite(self.fds[0], face[len(pixels):], 0)
    out = real(self, head, before[-1])
    took.append(time.monotonic() - start)
    # The filter is one picture late once it has started.
    changed.append(len(took) > 5 and not self.off and out not in before)
    levels.append(head[0 if len(head) == 1 else 4])
    del before[0]
    return out


photo.portrait.Live.__call__ = live


def files():
    return set(folder.glob('*.jpg'))


def finish(new):
    global shot
    lens, mode = plan[len(results)]
    seconds = time.monotonic() - shot[0]
    late = [b - a for a, b in zip(frames, frames[1:]) if b > shot[0]]
    good = len(new) == 1
    size = 'nothing saved'
    if good:
        output, = new
        size = subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'stream=width,height',
                                        '-of', 'csv=p=0', output], text=True, timeout=12).strip()
        good = size == (SIZE[mode] if lens == 'main' else OTHER[lens]) and output.stat().st_mode & 0o777 == 0o600
    if mode == 'portrait' and lens == 'front':
        size += ' plain, ' + app.notice if app.session.plain else ' blurred'
    elif mode == 'portrait':
        good = good and not app.session.plain
        size += f' depth {app.session.details.get("depth")} ms away, sharp at {app.session.spot}'
    if mode == 'portrait':
        size += (f', {len(took)} preview pictures, {sum(changed)} with blur, {sorted(took)[len(took) // 2] * 1e3:.0f} ms each,'
                 f' longest {max(took) * 1e3:.0f} ms')
        # Whether the real room gives the rear blur enough to go by is not ours to say.
        good = good and not app.session.live.off and levels[-1] == 7 and \
            (bool(sum(changed)) == bool(face) or lens == 'main' and not face)
        took.clear()
        changed.clear()
    if new and app.session and app.session.note:
        size += ', ' + app.session.note
    way = 'preview kept running' if app.session and not app.session.fallback else 'camera restarted'
    print('PASS' if good else 'FAIL', lens, mode or 'native', size, f'{seconds:.1f} s, {way},',
          f'longest preview gap {max(late, default=0):.2f} s, opened {opened}x', flush=True)
    results.append(good)
    shot = None


def drive():
    global shot, opened
    try:
        if time.monotonic() - started > 100:
            raise TimeoutError(f'{app.mode}: {app.status.get_text()}')
        if not app.window or not app.window.get_mapped():
            return True
        app.window.is_active = lambda: True
        if shot:
            if app.mode in ('idle', 'preview') and time.monotonic() - shot[0] > .3:
                finish(files() - shot[1])
                if len(results) == len(plan):
                    app.window.close()
                    return False
            return True
        lens, mode = plan[len(results)]
        if app.mode in ('idle', 'preview') and app.lens.get_selected() != index[lens, mode]:
            app.lens.set_selected(index[lens, mode])
        elif app.mode == 'idle' and app.shutter.get_sensitive():
            assert opened < 20 and not app.status.get_text().startswith('Preview unavailable')
            opened += 1
            app.shutter.emit('clicked')
        elif app.mode == 'preview' and app.fresh() and app.shutter.get_sensitive():
            assert (app.camera, app.capture_mode) == (lens, mode)
            if mode == 'portrait' and results:
                w, h = app.preview.get_width(), app.preview.get_height()
                scale = min(w / 360, h / 480)
                app.aim(None, 1, w / 2 + 36 * scale, h / 2 + 120 * scale)
                assert max(abs(app.session.spot[0] - .75), abs(app.session.spot[1] - .4)) < .001
            if mode == 'portrait':
                app.blur.set_value(7)
            shot = time.monotonic(), files()
            app.shutter.emit('clicked')
            if main and len(results) == len(plan) - 1:
                assert app.mode == 'processing'
                app.window.close()
                return False
    except Exception as exc:
        print('FAIL', type(exc).__name__, exc, flush=True)
        app.quit()
        return False
    return True


with tempfile.TemporaryDirectory(dir=tmp) as work:
    folder = Path(work) / 'photos'
    folder.mkdir(mode=0o700)
    photo.pictures = lambda: folder
    photo.GLib.timeout_add(50, drive)
    app.run([])
    if shot:
        finish(files() - shot[1])
        print('closed right after the shutter')
if len(results) != len(plan) or not all(results):
    raise SystemExit('FAIL A52 Photo window')
print('PASS A52 Photo window', sys.argv[1])
