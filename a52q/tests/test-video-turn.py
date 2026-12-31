"""test-video-turn.py APP OUT: A52 Video on the phone, which is said to lie on its side: a clip with a photo on Main and on Front.
Front also mirrored, and upright once each way: then one clip has to be the mirror image of the other."""
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import time

app_dir, out = map(Path, sys.argv[1:3])
sys.path.insert(0, str(app_dir))
import a52_video
from a52_video import GLib, Video

# Lens, how far the phone is turned to the right, 'Mirror selfies', how far its clip and photo have to turn to the right
PLAN = [('main', 90, True, 180), ('main', 270, False, 0), ('front', 90, False, 180), ('front', 270, False, 0), ('front', 90, True, 0),
        ('front', 270, True, 180), ('front', 0, False, 270), ('front', 0, True, 270)]
began, done, step, kept = time.monotonic(), 0, 'open', []


def check(right):
    clip, photo = app.last_clip, max(out.glob('*.jpg'), key=lambda f: f.stat().st_mtime)
    stream, = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v', '-show_entries',
                                                  'stream=width,height:stream_side_data=rotation', '-of', 'json', clip]))['streams']
    turned = -next((d['rotation'] for d in stream.get('side_data_list', []) if 'rotation' in d), 0) % 360
    with open(photo, 'rb') as file:
        word = next((w for w in (1, 3, 6, 8) if struct.pack('<HHIH', 274, 3, 1, w) in file.read(400) or file.seek(0)), None)
    print(*PLAN[done], 'clip', stream['width'], stream['height'], 'turned', turned, 'photo', word, flush=True)
    assert turned == right and word == {0: 1, 180: 3, 270: 8}[right] and stream['width'] > stream['height']
    if PLAN[done][1]:
        clip.unlink()
        photo.unlink()
        return
    kept.append((clip, photo.rename(out / f'kept{len(kept)}.jpeg')))
    if len(kept) == 2:
        for pair in zip(*kept):
            same, mirrored = (alike(*pair, look) for look in ('null', 'hflip'))
            print(pair[0].suffix, 'as it is', same, 'dB, in a mirror', mirrored, 'dB', flush=True)
            assert mirrored > same + 2


def alike(one, two, look):
    said = subprocess.run(['ffmpeg', '-nostdin', '-i', one, '-i', two, '-lavfi', '[0]scale=90:160,gblur=2[a];'
                           f'[1]scale=90:160,gblur=2,{look}[b];[a][b]psnr', '-frames:v', '1', '-f', 'null', '-'], capture_output=True, text=True)
    return float(re.search('average:([0-9.]+|inf)', said.stderr)[1])


def drive():
    global done, step
    try:
        assert time.monotonic() - began < 180, ('too long', done, step, app.mode, app.status.get_text())
        if not app.window:
            return True
        lens, turn, _, right = PLAN[done]
        ready = getattr(app, 'first', None) is not None and time.monotonic() - app.first > 1
        if step == 'open' and app.mode in ('idle', 'preview'):
            app.camera.set_selected(('main', 'front', 'wide', 'macro').index(lens))
            app.hold.turn = turn
            if app.mode == 'idle':
                app.button.emit('clicked')
            step = 'preview'
        elif step == 'preview' and app.mode == 'preview' and ready and app.lens == lens:
            app.button.emit('clicked')
            step = 'record'
        elif step == 'record' and app.mode == 'recording' and ready and app.shutter.get_sensitive():
            app.shutter.emit('clicked')
            step = 'photo'
        elif step == 'photo' and app.shutter.get_sensitive() and time.monotonic() - app.first > 3:
            app.button.emit('clicked')
            step = 'stop'
        elif step == 'stop' and app.mode in ('idle', 'preview') and not getattr(app, 'saving', False):      # parfocal keeps the preview
            check(right)
            done, step = done + 1, 'open'
            if done == len(PLAN):
                print('PASS')
                app.window.close()
                return False
    except Exception as error:
        print('FAIL', done, step, type(error).__name__, error, flush=True)
        app.closing = True
        app.halt() if app.mode in ('preview', 'recording') else app.quit()
        return False
    return True


a52_video.pictures = lambda: out
a52_video.photo_option = lambda name, usual=False: name == 'mirror' and PLAN[done][2]
a52_video.recorder.video_snap.COMMAND = app_dir / 'a52-photo'
Video.video_folder = lambda self: out
a52_video.level.Hold.run = lambda self, wanted: None      # the phone itself lies still
app = Video()
GLib.timeout_add(50, drive)
app.run([])
