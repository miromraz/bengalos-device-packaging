"""Use synthetic H.264 and AAC to exercise interrupted capture and retry."""
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch

base = Path(__file__).resolve().parents[1] / 'recording'
sys.path.insert(0, str(base))
import recorder


def raises(kind, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except kind:
        return
    raise AssertionError(f'Expected {kind}')


def write(desc, *args, **kwargs):
    shutil.copyfile(fixture, re.search('location=(.*)', desc)[1])


def fail_after(*args, **kwargs):
    write(*args, **kwargs)
    raise RuntimeError('Camera stopped')


def collision(*args, **kwargs):
    write(*args, **kwargs)
    out.write_bytes(b'other')


def abort(*args, **kwargs):
    write(*args, **kwargs)
    os._exit(5)


def check(original, rotation):
    assert not original.exists()
    assert out.stat().st_mode & 0o777 == 0o600
    tracks = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-show_entries',
        'stream=codec_name,width,height,nb_frames:stream_side_data=rotation', '-of', 'json', out]))['streams']
    video, audio = tracks
    assert (video['width'], video['height']) == (1920, 1080)
    assert (video['codec_name'], audio['codec_name']) == ('h264', 'aac')
    if rotation:
        assert video['side_data_list'][0]['rotation'] == rotation
    else:
        assert 'side_data_list' not in video and int(video['nb_frames']) == 30
    out.unlink()


with tempfile.TemporaryDirectory(prefix="A52 'test' ") as tmp:
    folder = Path(tmp)
    out = folder / 'video.mp4'
    fixture = folder / 'fixture.mkv'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=size=1920x1088:rate=30:duration=2',
                    '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo:d=4', '-vf', 'setpts=PTS+1/TB',
                    '-c:v', 'libx264', '-preset', 'ultrafast', '-threads', '2', '-c:a', 'aac', fixture], check=True)

    with patch.object(recorder.gst_run, 'run', side_effect=RuntimeError('No camera')):
        raises(RuntimeError, recorder.record, out, 1080, 1)
    assert list(folder.iterdir()) == [fixture]
    with patch.object(recorder.gst_run, 'run', write), patch.object(
            recorder, 'check_track_times', side_effect=ValueError('Track timing outside limits')):
        raises(recorder.InterruptedCapture, recorder.record, out, 1080, 1, on_frame=lambda _: None)
    [(_, original, _)] = recorder.pending(folder)
    assert original.read_bytes() == fixture.read_bytes() and not out.exists()
    recorder.recover(original, out)
    check(original, -90)
    print('PASS recovery after timing refusal')
    # Sound that starts late, ends early or stops a little before the pictures: the clip is saved with all it has.
    for start, end, want in (1.1, 4, 2), (0, 1.6, 2), (0, 2.9, 1.9):
        late = folder / 'late.mkv'
        subprocess.run(['ffmpeg', '-v', 'error', '-i', fixture, '-itsoffset', str(start), '-f', 'lavfi',
                        '-i', f'anullsrc=r=48000:cl=stereo:d={end - start}', '-map', '0:v', '-map', '1:a', '-c:v', 'copy', '-c:a', 'aac', late], check=True)
        with patch.object(recorder.gst_run, 'run', lambda desc, *args, **kwargs: shutil.copyfile(late, re.search('location=(.*)', desc)[1])):
            recorder.record(out, 1080, None, on_frame=lambda _: None, stop=threading.Event())
        _, video, audio = recorder.probe(str(out))
        assert abs(video[0]) < .001 and abs(video[1] - want) < .05 and not recorder.pending(folder), (start, end, video, audio)
        assert abs(audio[0] - max(start - 1, 0)) < .025 and abs(audio[1] - min(end - 1, want)) < .05, (start, end, audio)
        out.unlink()
        late.unlink()
    print('PASS clips with late or lost sound')
    for failure in ('mux', 'collision', 'device', 'exit'):
        capture = {'mux': write, 'collision': collision, 'device': fail_after, 'exit': abort}[failure]
        with patch.object(recorder.gst_run, 'run', capture), patch.object(
                recorder, 'finish', side_effect=OSError('remux failed') if failure == 'mux' else recorder.finish):
            if failure == 'exit':
                child = os.fork()
                if child == 0:
                    recorder.record(out, 1080, 1)
                    os._exit(6)
                assert os.waitpid(child, 0)[1] == 5 << 8
            else:
                raises(recorder.InterruptedCapture, recorder.record, out, 1080, 1,
                       camera='front', on_frame=lambda _: None)
        [(stamp, original, lens)] = recorder.pending(folder)
        assert original.stat().st_mode & 0o777 == 0o600
        assert original.read_bytes() == fixture.read_bytes()
        if failure == 'collision':
            raises(ValueError, recorder.recover, original, out)
            assert out.read_bytes() == b'other'
            out.unlink()
        with original.open('rb') as busy:
            fcntl.flock(busy, fcntl.LOCK_EX)
            raises(BlockingIOError, recorder.recover, original, out)
            raises(BlockingIOError, recorder.discard, original, original.lstat())
        with patch.object(recorder.os, 'link', side_effect=OSError(28, 'Full disk')):
            raises(OSError, recorder.recover, original, out)
        assert not out.exists() and original.read_bytes() == fixture.read_bytes()
        if failure == 'exit':
            subprocess.run([sys.executable, base / 'a52-record', '--recover', original, out], check=True)
            check(original, None)
        else:
            assert lens == 'Front'
            recorder.recover(original, out)
            check(original, 90)
        print('PASS recovery after', failure)
    # The phone on its side: Main then lies on its head or as the sensor does, Front the other way around.
    for lens, turn, rotation in ('main', 90, 180), ('main', 270, 0), ('front', 90, 180), ('front', 180, -90):
        with patch.object(recorder.gst_run, 'run', write), patch.object(recorder, 'publish', side_effect=OSError):
            raises(recorder.InterruptedCapture, recorder.record, out, 1080, None, on_frame=lambda _: None, stop=threading.Event(),
                   camera=lens, turn=turn)
        [(_, original, _)] = recorder.pending(folder)
        recorder.recover(original, out)
        shown = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v', '-show_entries', 'stream_side_data=rotation',
                                                    '-of', 'json', out]))['streams'][0]
        assert recorder.lies(shown, rotation) and not recorder.lies(shown, rotation + 90), (lens, turn, shown)
        out.unlink()
    print('PASS clips of a phone on its side')
    with (patch.object(recorder.gst_run, 'run', write),
          patch.object(recorder.video_snap, 'position', lambda: (48.8584, -12.2945, None, 0))):
        recorder.record(out, 1080, 1)
    tags = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format_tags', '-of', 'json', out]))['format']['tags']
    assert tags['location'].startswith('+48.8584-12.2945') or tags['location'].startswith('+48.8584-012.2945'), tags
    out.unlink()
    with patch.object(recorder.gst_run, 'run', write):
        recorder.record(out, 1080, 1)
    assert set(folder.iterdir()) == {fixture, out}
    assert b'loci' not in out.read_bytes()
    out.unlink()
    bad = folder / '.a52-main-1080-live-abcdefgh.mkv'
    bad.symlink_to(fixture)
    raises(ValueError, recorder.recover, bad, out)
    assert not recorder.pending(folder)
    bad.unlink()
    bad.write_bytes(b'broken file')
    bad.chmod(0o644)
    assert not recorder.pending(folder)
    raises(ValueError, recorder.recover, bad, out)
    bad.chmod(0o600)
    raises(subprocess.CalledProcessError, recorder.recover, bad, out)
    assert bad.read_bytes() == b'broken file' and not out.exists()
    before = bad.lstat()
    bad.write_bytes(b'changed')
    raises(ValueError, recorder.discard, bad, before)
    assert bad.exists()
    recorder.discard(bad, bad.lstat())
    assert not bad.exists()
    print('PASS active capture, no replacement, retry after disk full, normal cleanup, malformed and unsafe inputs')
