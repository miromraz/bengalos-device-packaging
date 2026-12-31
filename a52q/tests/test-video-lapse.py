"""test-video-lapse.py APP OUT: Hyperlapse of A52 Video on the phone's selfie and ultra-wide cameras, the last one with a set length, then a Single Take on the selfie camera."""
import json
from pathlib import Path
import subprocess
import sys
import time

app_dir, out = map(Path, sys.argv[1:3])
sys.path.insert(0, str(app_dir))
import a52_video
from a52_video import GLib, Video

SECONDS = 9
PLAN = [('front', 'x8'), ('wide', 'x4'), ('front', 'x64'), ('front', 'take')]
began, done, step = time.monotonic(), 0, 'open'


def check():
    lens, speed = PLAN[done]
    said = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-count_packets', '-show_entries', 'stream=codec_type,width,height,'
                                               'avg_frame_rate,nb_read_packets:format=duration', '-of', 'json', app.last_clip]))
    if speed == 'take':
        video, sound = said['streams']
        photos = sorted(out.glob('*.jpg'))
        print(app.status.get_text(), [f.name for f in photos], app.replay.path, flush=True)
        assert 280 <= int(video['nb_read_packets']) <= 330 and 2 <= len(photos) <= 4 and app.best.path in photos and app.replay.path.exists()
        return
    video, = said['streams']                      # no sound
    count, length = int(video['nb_read_packets']), float(said['format']['duration'])
    print(lens, speed, video['width'], video['height'], video['avg_frame_rate'], count, 'pictures', f'{length:.3f} s', flush=True)
    assert (video['codec_type'], video['width'], video['height']) == ('video', 1920, 1080)
    assert abs(count - taken * 30 / int(speed[1:])) <= 3 and abs(length - count / 30) < .04, (taken, count, length)
    app.last_clip.unlink()


def drive():
    global done, step, taken
    try:
        assert time.monotonic() - began < 118, ('too long', done, step, app.mode, app.status.get_text())
        if not app.window:
            return True
        lens, speed = PLAN[done]
        ready = getattr(app, 'first', None) is not None and time.monotonic() - app.first > 1
        if step == 'open' and app.mode in ('idle', 'preview') and app.camera.get_sensitive():
            app.camera.set_selected(('main', 'front', 'wide', 'macro').index(lens))
            app.take.set_active(speed == 'take')
            if speed != 'take':
                app.resolution.set_selected({mode: n for n, mode in app.lapse_modes.items()}[speed])
            app.length.set_selected(speed == 'x64')
            if app.mode == 'idle':
                app.button.emit('clicked')
            step = 'preview'
        elif step == 'preview' and app.mode == 'preview' and ready and app.lens == lens and app.button.get_sensitive():
            assert app.hyperlapse == (speed != 'take' and speed) and app.take.get_active() == (speed == 'take') and not app.gyro
            assert app.length.get_visible() == (speed != 'take')
            app.button.emit('clicked')
            step = 'record'
        elif step == 'record' and app.mode == 'recording' and app.first and time.monotonic() - app.first > SECONDS:
            print(app.status.get_text(), flush=True)
            taken = time.monotonic() - app.first
            if speed not in ('x64', 'take'):          # which end by themselves
                app.button.emit('clicked')
            step = 'stop'
        elif step == 'stop' and app.mode in ('idle', 'preview') and app.last_clip and app.last_clip.exists() and not getattr(app, 'saving', False):
            check()
            done, step = done + 1, 'open'
            if done == len(PLAN):
                print('PASS')
                app.closing = True
                app.window.close()
                return False
    except Exception as error:
        print('FAIL', done, step, type(error).__name__, error, flush=True)
        app.closing = True
        app.halt() if app.mode in ('preview', 'recording') else app.quit()
        return False
    return True


a52_video.LENGTHS[1] = SECONDS / 60 + .01
a52_video.pictures = lambda: out
Video.video_folder = lambda self: out
app = Video()
GLib.timeout_add(50, drive)
app.run([])
