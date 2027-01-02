"""
test-super-slow.py: the made-up pictures and the lamp correction against a scene that is known. Needs only a graphics chip.
test-super-slow.py APP OUT: also Super slow in A52 Video on the phone. OUT gets the clip.
"""
from pathlib import Path
import json
import math
import random
import subprocess
import sys
import time

here = Path(__file__).resolve().parent
sys.path[:0] = [sys.argv[1]] if len(sys.argv) > 1 else [str(here.parent / 'recording'), str(here.parent / 'photos')]
import super_slow
from super_slow import FPS, MORE, ROWS, SIZE, WIDTH


def texture(seed, low, high):
    """Rows of soft noise, longer than the picture"""
    random.seed(seed)
    rows = []
    row = [0.] * (WIDTH + 512)
    for _ in range(ROWS):
        fresh = [random.uniform(low, high) for _ in range(len(row) // 8 + 2)]
        wide = [fresh[i // 8] * (1 - i % 8 / 8) + fresh[i // 8 + 1] * (i % 8 / 8) for i in range(len(row))]
        row = [.8 * a + .2 * b for a, b in zip(row, wide)] if rows else wide
        rows.append(bytes(int(v) for v in row))
    return rows


def scene(moment, back, front, lamp=0.):
    """At a time in 1/960 s: the background goes 1 px left, a bar 3 px right. The lamp's beat is 100 a second."""
    picture = bytearray()
    x = 200 + 3 * moment
    for y in range(ROWS):
        row = bytearray(back[y][moment:moment + WIDTH])
        if 200 <= y < 500:
            row[x:x + 300] = front[y][:300]
        if lamp:
            gain = 1 + lamp * math.sin(2 * math.pi * 100 * (moment / 960 + y / ROWS * .004))
            row = row.translate(bytes(min(255, round(v * gain)) for v in range(256)))
        picture += row
    return picture + bytes([128]) * (WIDTH * ROWS // 2)


def noise(one, two):
    """Peak signal to noise ratio of the brightness, dB"""
    error = [(a - b)**2 for a, b in zip(one[:WIDTH * ROWS:11], two[:WIDTH * ROWS:11])]
    return 10 * math.log10(255**2 / max(1e-9, sum(error) / len(error)))


def offline():
    back, front = texture(1, 40, 180), texture(2, 90, 250)
    real = [scene(MORE * n, back, front) for n in range(5)]
    chip = super_slow.Between(WIDTH, ROWS)
    results = []
    for place, picture in enumerate(chip(real, [MORE] * 4)):
        if place % MORE:
            results.append(noise(picture, scene(place, back, front)))
        else:
            assert picture == real[place // MORE], place
    assert not chip.gl('GetError')
    chip.leave()
    print('made up:', *(f'{v:.1f}' for v in results), 'dB')
    assert len(results) == 12 and min(results) > 36, results
    # A lost picture: twice as many in its place
    assert super_slow.steps([0, 4_166_667, 12_500_000, 16_666_667]) == [4, 8, 4]

    lit = [(round(n * 1e9 / FPS), scene(MORE * n, back, front, .15)) for n in range(24)]
    before = [noise(p, scene(MORE * n, back, front)) for n, (_, p) in enumerate(lit)]
    t = time.monotonic()
    assert super_slow.even(lit) > 3
    took = time.monotonic() - t
    after = [noise(p, scene(MORE * n, back, front)) for n, (_, p) in enumerate(lit)]
    print(f'lamp: {min(before):.1f} dB before, {min(after):.1f} after, {took:.2f} s')
    assert min(after) > 36 and min(before) < 30
    # Noise is not a lamp
    random.seed(3)
    dark = [(round(n * 1e9 / FPS), bytearray(random.choices(range(2, 9), k=SIZE // 16)) * 16) for n in range(30)]
    kept = [bytes(p) for _, p in dark]
    clear = super_slow.even(dark)
    print(f'noise: {clear:.2f}')
    assert clear < 2 and all(a == b for a, (_, b) in zip(kept, dark))


def turned():
    """The moment lies as the phone was held at the press, also if it is turned in the second after it."""
    moment = super_slow.Moment.__new__(super_slow.Moment)
    moment.pressed = super_slow.threading.Event()
    moment.press(90)
    assert moment.turn == 90 and moment.pressed.is_set()


turned()
offline()
if len(sys.argv) < 3:
    raise SystemExit('PASS')

out = Path(sys.argv[2])
import a52_video
from a52_video import GLib, Video

began, steps = time.monotonic(), []


def drive():
    now = time.monotonic()
    try:
        assert now - began < 90, ('too long', steps, app.mode, app.status.get_text())
        if not app.window:
            return True
        if not steps:
            assert app.slowest is not None, 'no Super slow'
            app.resolution.set_selected(app.slowest)
            app.lamp.set_active(True)
            steps.append('open')
            app.button.emit('clicked')
        elif steps[-1] == 'open' and app.mode == 'preview' and app.first and now - app.first > 4:
            print('viewfinder:', app.direct.count, 'pictures in', round(now - app.first, 1), 's', flush=True)
            assert a52_video.LAMP.read_text().strip() == '8'
            app.button.emit('clicked')
            assert not app.resolution.get_sensitive()
            steps.append(('press', now))
        elif len(steps) == 2 and app.mode == 'idle':
            print('from the press to the clip:', round(now - steps[1][1], 1), 's')
            print(app.status.get_text())
            assert a52_video.LAMP.read_text().strip() == '0'
            app.lamp.set_active(False)
            # The ordinary camera still works in the same window, and switching while it is open too.
            app.resolution.set_selected(0)
            app.button.emit('clicked')
            steps.append('normal')
        elif steps[-1] == 'normal' and app.mode == 'preview' and app.first and now - app.first > 2:
            assert app.finder.size == (1920, 1080)
            app.resolution.set_selected(app.slowest)
            steps.append('back')
        elif steps[-1] == 'back' and app.mode == 'preview' and app.first and now - app.first > 2:
            assert app.finder.size == (1280, 720) and app.direct.count > 300, app.direct.count
            steps.append('end')
            app.quit()
            return False
    except Exception as problem:
        print('FAIL', repr(problem))
        app.quit()
        return False
    return True


app = Video()
app.video_folder = lambda: out
kept = {}
save = super_slow.save


def watched(moment, output, progress, rotation):
    kept.update(before=[t for t, _ in moment.before], slow=[t for t, _ in moment.slow], after=[t for t, _ in moment.after])
    kept['output'] = output
    began = time.monotonic()
    count = save(moment, output, progress, rotation)
    kept.update(count=count, took=time.monotonic() - began)
    return count


super_slow.save = watched
GLib.timeout_add(100, drive)
app.run()
assert steps[-1] == 'end', steps
gaps = [round((b - a) * FPS / 1e9, 2) for a, b in zip(kept['slow'] + kept['after'][:1], kept['slow'][1:] + kept['after'][:1])]
print('pictures:', *(len(kept[k]) for k in ('before', 'slow', 'after')), 'longest gap', max(gaps), 'made in', round(kept['took'], 1), 's')
info = json.loads(subprocess.check_output([
    'ffprobe', '-v', 'error', '-count_frames', '-show_entries',
    'stream=codec_name,width,height,nb_read_frames,duration,color_range,color_space:stream_side_data=rotation', '-of', 'json', kept['output']]))
stream, = info['streams']
print({k: v for k, v in stream.items() if k != 'side_data_list'}, stream['side_data_list'])
assert (stream['codec_name'], stream['width'], stream['height']) == ('h264', 1280, 720)
assert int(stream['nb_read_frames']) == kept['count'] and stream['color_range'] == 'pc'
assert any(d.get('rotation') == -90 for d in stream['side_data_list'])
assert [len(kept[k]) for k in ('before', 'slow', 'after')] == [30, 96, 30] and max(gaps) < 1.5
print('PASS')
