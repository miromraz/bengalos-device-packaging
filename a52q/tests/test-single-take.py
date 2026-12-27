#!/usr/bin/env python3
"""Offline selection and JPEG checks, using synthetic contrast and motion only."""
from pathlib import Path
import subprocess as sp
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'recording'))
from single_take import WIDTH, HEIGHT, Frames, choose, measure, save


def stripes(step, bias=0, phase=0):
    return bytes(bias + (200 if (x + phase) // step % 2 else 40)
                 for _ in range(HEIGHT) for x in range(WIDTH))


sharp = stripes(10)
flat = bytes([120] * len(sharp))
clipped = bytes(len(sharp))
blur = bytes(sum(sharp[max(0, i-2):i+3]) // 5 for i in range(len(sharp)))
assert measure(sharp)[0] > measure(blur)[0] > measure(flat)[0] > measure(clipped)[0]
assert choose([(0, 0, clipped), (8, .26, flat), (16, .51, sharp)]) == [16]
assert choose([(0, 0, sharp), (32, 1.1, stripes(10, 12)), (64, 2.2, sharp)]) == [0]
# A half-period shift puts an extra edge inside the scored area.
assert choose([(0, 0, sharp), (8, .26, stripes(10, phase=10)),
               (40, 1.3, stripes(10, phase=10)), (80, 2.6, stripes(10, phase=5)),
               (120, 4, stripes(10, phase=15))]) == [80, 0, 40]
print('PASS sharpness, exposure, temporal spacing, duplicates, brightness drift and limit')


def run(*args):
    return sp.check_output(['ffmpeg', '-v', 'error', '-nostdin', '-xerror', '-filter_threads', '1',
                            *args], timeout=35)


with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    source = folder / 'source.mp4'
    clip = folder / 'test take.mp4'
    target = folder / 'Pictures'
    run('-f', 'lavfi', '-i', 'testsrc2=size=1920x1080:rate=30:duration=3',
        '-vf', "select='not(eq(mod(n,9),4))'", '-fps_mode', 'passthrough',
        '-threads', '1', '-c:v', 'libx264', '-g', '20', '-bf', '2', '-preset', 'ultrafast', source)
    run('-display_rotation:v:0', '-90', '-i', source, '-c', 'copy', clip)
    saved = list(save(clip, target))
    assert 2 <= len(saved) <= 4 and '-best-' in saved[0].name and '-mono-' in saved[-1].name
    video = Frames(clip)
    for path in saved:
        assert path.stat().st_mode & 0o777 == 0o600
        index = int(path.stem.rsplit('-', 1)[1]) - 1
        assert index % 8 == 0 and index < len(video.pts)
        if path != saved[-1]:
            assert path.read_bytes() == video.jpeg(index)
        chroma = run('-i', path, '-vf', 'extractplanes=u', '-threads', '1', '-f', 'rawvideo', '-')
        assert len(chroma) == 1080 * 1920 // 4
        if path == saved[-1]:
            assert max(chroma) - min(chroma) <= 2
        else:
            assert max(chroma) - min(chroma) > 20
    copies = list(save(clip, target))
    assert not set(copies).intersection(saved)
    assert [p.read_bytes() for p in copies] == [p.read_bytes() for p in saved]
    with patch.object(Frames, 'identity', side_effect=[(1,), (2,)]):
        try:
            list(save(clip, target))
        except ValueError as exc:
            assert 'changed' in str(exc)
        else:
            raise AssertionError('Accepted changed source')
    print('PASS variable cadence, rotated JPEGs, monochrome chroma, collision and changed source')
