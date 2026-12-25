"""Simulate a late filename collision and recover in a new GTK process."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

device = sys.argv[1:] == ['--installed']
if not __debug__ or not (device or len(sys.argv) == 1):
    raise SystemExit('Run without optimization, with no arguments or --installed')
if device:
    if Path('/proc/device-tree/model').read_bytes() != b'Samsung Galaxy A52\0':
        raise SystemExit('Wrong model')
    root = Path(os.environ['TMPDIR']).resolve()
    assert root.is_relative_to(Path('/run/user') / str(os.getuid()))
    assert root.stat().st_mode & 0o777 == 0o700
    assert subprocess.check_output(['findmnt', '-rn', '-o', 'FSTYPE', '-T', root]).strip() == b'tmpfs'

base = Path.home() / '.local/lib/a52-video' if device else Path(__file__).resolve().parents[1] / 'recording'
sys.path.insert(0, str(base))
from a52_video import Video, GLib
import recorder


def check_output(clip):
    assert clip.stat().st_mode & 0o777 == 0o600
    video, audio = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-show_entries',
        'stream=codec_name,width,height,nb_frames,channels:stream_side_data=rotation', '-of', 'json', clip]))['streams']
    assert (video['codec_name'], video['width'], video['height']) == ('h264', 1920, 1080)
    assert video['side_data_list'][0]['rotation'] == -90
    assert (audio['codec_name'], audio['channels']) == ('aac', 2)
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-threads', '3', '-noautorotate',
                    '-i', clip, '-fps_mode', 'passthrough', '-enc_time_base:v', 'demux',
                    '-f', 'null', '-'], timeout=25, check=True)
    print('Decoded frames', video['nb_frames'], 'AAC', audio['nb_frames'], 'rotation -90, mode 0600')


def simulate(desc, *args, **kwargs):
    # Reproduce the same race without using a host camera or microphone.
    if 'filesink' in desc:
        shutil.copyfile(folder / 'fixture.mkv', re.search('location=(.*)', desc)[1])
    kwargs['on_frame'](bytes(288 * 512 * 3))
    assert kwargs['stop'].wait(10)


def drive():
    try:
        if time.monotonic() - started > 35:
            raise TimeoutError(steps)
        if not app.window:
            return True
        step = steps[-1] if steps else None
        if not step and retry:
            assert app.mode == 'idle' and app.recovery.get_visible()
            assert app.clips.get_selected() == 0 and len(app.unfinished) == 1
            assert 'Main' in app.clips.get_selected_item().get_string()
            if not device:
                with patch('a52_video.Gtk.AlertDialog.choose') as choose:
                    app.discard.emit('clicked')
                    _, _, answer, selection = choose.call_args.args
                    with patch('a52_video.Gtk.AlertDialog') as alert:
                        alert.choose_finish.return_value = 0
                        answer(alert, None, selection)
                    assert selection[0].exists()
            app.retry.emit('clicked')
            assert app.mode == 'recovering' and not app.button.get_sensitive()
            steps.append('retry')
        elif not step:
            assert not app.recovery.get_visible()
            app.button.emit('clicked')
            steps.append('preview')
        elif step == 'preview' and app.mode == 'preview' and app.first:
            app.button.emit('clicked')
            steps.append('record')
        elif step == 'record' and app.mode == 'recording' and app.first:
            if time.monotonic() - app.first > 2:
                with dest.open('xb') as f:
                    f.write(b'Occupied')
                app.button.emit('clicked')
                steps.append('stop')
        elif app.mode == 'idle':
            assert dest.read_bytes() == b'Occupied'
            if step == 'stop':
                assert app.recovery.get_visible() and 'Recover clip' in app.status.get_text()
                assert not app.last.get_visible() and len(app.unfinished) == 1
                pending = app.unfinished[0][1]
                assert pending.stat().st_mode & 0o777 == 0o600 and pending.stat().st_size > 0
            elif step == 'retry':
                assert app.last.get_visible() and not app.recovery.get_visible()
                assert app.last_clip.is_file() and app.last_clip != dest
            else:
                raise AssertionError(app.status.get_text())
            steps.append('done')
            app.window.close()
            return False
    except Exception as exc:
        print(type(exc).__name__, exc, steps, app.status.get_text(), flush=True)
        app.window.close()
        return False
    return True


if __name__ == '__main__':
    phase = os.environ.get('A52_RETRY_PHASE')
    if not phase:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            if not device:
                subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=size=1920x1088:rate=30:duration=2',
                                '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo:d=4', '-vf', 'setpts=PTS+1/TB',
                                '-c:v', 'libx264', '-preset', 'ultrafast', '-threads', '2', '-c:a', 'aac',
                                folder / 'fixture.mkv'], check=True)
            for phase in ('capture', 'retry'):
                subprocess.run([sys.executable, '-Bu', *sys.argv], check=True, timeout=48,
                               env=dict(os.environ, TMPDIR=tmp, A52_RETRY_PHASE=phase))
            [clip] = folder.glob('A52-recovered-*.mp4')
            assert not list(folder.glob('*.mkv' if device else '.a52-*.mkv'))
            assert (folder / 'collision.mp4').read_bytes() == b'Occupied'
            check_output(clip)
            print('PASS collision, restart, recover, original cleanup, no overwrite', 'device' if device else 'simulation')
    else:
        folder = Path(os.environ['TMPDIR'])
        dest = folder / 'collision.mp4'
        steps = []
        started = time.monotonic()
        retry = phase == 'retry'
        if retry:
            recorder.gst_run.run = lambda *a, **k: sys.exit('Recovery must not start a camera')
        elif not device:
            recorder.gst_run.run = simulate
        app = Video()
        app.video_folder = lambda: folder
        app.destination = lambda: dest
        GLib.timeout_add(100, drive)
        assert app.run([]) == 0
        assert steps[-1] == 'done', steps
        print(steps)
