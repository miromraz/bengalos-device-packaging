#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check Single Take replay selection and decoded presentation, without a camera."""
from pathlib import Path
import subprocess as sp
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'recording'))
import single_take as take


def activity(n):
    base = [50, 90, 150, 100] * 36
    if n == 4:
        return [v+60 for v in base]
    if 19 <= n <= 23 and n%2:
        return base[::-1]
    return base


samples = [(n*8, n/4, activity(n)) for n in range(36)]
assert 4.0 < take.replay_start(samples, 9.0, 1.0) < 5
steady = [(n*8, n/4, activity(0)) for n in range(36)]
assert take.replay_start(steady, 9.0, 2.0) == 1.25
assert take.replay_start(steady, 9.0, 0) == 0
assert take.replay_start(steady, 9.0, 8.75) == 7.4
assert take.replay_start(steady, 1.59, 0) is None
print('PASS motion selection, exposure change, still, early stop and boundaries')


def ff(*args):
    return sp.check_output(['ffmpeg', '-v', 'error', '-nostdin', '-xerror', '-threads', '1',
                            '-filter_threads', '1', *args], timeout=35)


with tempfile.TemporaryDirectory() as work:
    folder = Path(work)
    plain = folder / 'original.mp4'
    clip = folder / 'take 1.mp4'
    # Rotation makes the left stripe appear at the top. The timestamps have gaps.
    ff('-f', 'lavfi', '-i', 'testsrc2=size=1920x1080:rate=30:duration=3',
       '-f', 'lavfi', '-i', 'anullsrc=r=48000:d=3:cl=stereo',
       '-vf', "drawbox=x=0:y=0:w=300:h=ih:color=white:t=fill,drawbox=x=1620:y=0:w=300:h=ih:color=black:t=fill,select='not(eq(mod(n,9),4))'",
       '-threads', '1', '-fps_mode', 'passthrough', '-c:v', 'libx264', '-g', '20', '-bf', '2',
       '-preset', 'ultrafast', '-c:a', 'aac', plain)
    ff('-display_rotation:v:0', '-90', '-i', plain, '-c', 'copy', clip)
    original = clip.read_bytes()
    occupied = folder / 'take 1-replay.mp4'
    occupied.write_bytes(b'old')
    output = list(take.save(clip, folder / 'Pictures', True))
    replay = output[-1]
    assert replay.name == 'take 1-replay-1.mp4' and occupied.read_bytes() == b'old'
    assert replay.stat().st_mode & 0o777 == 0o600
    assert len(output) >= 3 and all(path.suffix == '.jpg' for path in output[:-1])
    raw = ff('-i', replay, '-vf', 'scale=54:96,format=gray', '-threads', '1',
             '-fps_mode', 'passthrough', '-f', 'rawvideo', '-')
    assert len(raw) == 135*54*96
    part = 45*54*96
    assert raw[:part] == raw[part:part*2] == raw[part*2:]
    assert min(raw[:54*10]) > 220 and max(raw[54*86:54*96]) < 30
    assert len({raw[k:k+5184] for k in range(0,part,5184)}) > 30
    print('PASS 135 decoded frames, 3 exact copies, portrait direction, VFR source and collision')
    video = take.Frames(clip)
    with patch.object(take, 'check_replay', side_effect=ValueError('bad timeline')):
        try:
            take.save_replay(video, 0)
        except ValueError:
            pass
        else:
            raise AssertionError('Accepted malformed timeline')
    assert not list(folder.glob('.a52-replay-*'))
    assert len(list(folder.glob('*replay*.mp4'))) == 2
    assert clip.read_bytes() == original
    clip.write_bytes(b'changed')
    try:
        take.save_replay(video, 0)
    except ValueError:
        pass
    else:
        raise AssertionError('Accepted replaced input')
    print('PASS invalid edit cleanup, stale input and intact original')
