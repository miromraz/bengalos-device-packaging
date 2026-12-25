#!/usr/bin/env python3
"""Compare main-camera WB requests, ISP acknowledgements and NV12 chroma.
Run only on the locked handset in a private tmpfs directory. No media export.
"""
import argparse
import itertools
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
modes = parser.add_mutually_exclusive_group()
modes.add_argument('--dense', action='store_true', help='include single-frame changes')
modes.add_argument('--uneven', action='store_true', help='use variable-length runs')
args = parser.parse_args()
if not __debug__ or os.geteuid() == 0:
    sys.exit('Run as the camera user with Python assertions enabled')
runtime = Path(os.environ['XDG_RUNTIME_DIR']).resolve()
fs = subprocess.check_output(['findmnt', '-n', '-o', 'FSTYPE', '-T', runtime], text=True)
if fs.strip() != 'tmpfs' or runtime.stat().st_uid != os.getuid():
    sys.exit('A private tmpfs runtime directory is required')
assert Path('/proc/device-tree/model').read_bytes().rstrip(b'\0') == b'Samsung Galaxy A52'
sys.path.insert(0, str(Path.home() / '.local/lib/a52-video'))
from white_balance import prepare

directory, points = prepare()
assert len(points) == 5
bursts = [(1, 12), (5, 12), (1, 12), (5, 12), (1, 12)]
if args.uneven:
    bursts = [(5, 8), (1, 5), (5, 9), (1, 7), (5, 8), (1, 8)]
if args.dense:
    bursts = [(1, 1), (5, 9), (1, 9)] + [(5, 1), (1, 1)] * 5 + [(5, 8), (1, 8)]
count = sum(n for _, n in bursts)
script = ['frames:']
start = 0
for number, length in bursts:
    script += [f'  - {start}:', '      AwbEnable: false',
               '      ColourGains: [ %.8f, %.8f ]' % tuple(points[number - 1][1:])]
    start += length


def label(pair):
    return next((i for i, pt in enumerate(points, 1)
                 if max(abs(a - b) for a, b in zip(pair, pt[1:])) < .0001), 0)


def runs(labels):
    return [(v, len(list(g))) for v, g in itertools.groupby(labels)]


with tempfile.TemporaryDirectory(dir=directory.name) as tmp:
    path = Path(tmp)
    assert os.statvfs(tmp).f_bavail * os.statvfs(tmp).f_frsize > 320_000_000
    (path / 'steps.yaml').write_text('\n'.join(script) + '\n')
    p = subprocess.run(['cam', '-c', '/base/soc@0/cci@ac4a000/i2c-bus@0/camera@2d',
                        '--stream', 'pixelformat=NV12,width=1920,height=1088',
                        '--script=steps.yaml', f'--capture={count}', '--metadata', '--file=f-#.raw'],
                       cwd=tmp, capture_output=True, text=True, timeout=40,
                       env=dict(os.environ, LIBCAMERA_LOG_NO_COLOR='1', LIBCAMERA_LOG_LEVELS='Camss:DEBUG'))
    if p.returncode:
        print('cam exit', p.returncode)
        sys.exit(2)
    seq = [int(x) for x in re.findall(r'seq: (\d+)', p.stdout)]
    meta = [label(tuple(map(float, x))) for x in re.findall(
        r'ColourGains = \[ ([0-9.]+), ([0-9.]+) \]', p.stdout)]
    ack = [(int(s), label((float(r), float(b)))) for s, r, b in re.findall(
        r'ISP acknowledged WB frame (\d+) gains=([\d.]+),([\d.]+)', p.stderr)]
    files = sorted(path.glob('f-*.raw'), key=lambda f: int(re.search(r'(\d+)\.raw$', f.name)[1]))
    print('counts', len(seq), len(meta), len(ack), len(files))
    assert len(seq) == len(meta) == len(files) == count and ack
    print('sequence gaps', sum(b != a + 1 for a, b in zip(seq, seq[1:])))
    assert all(b == a + 1 for a, b in zip(seq, seq[1:]))
    events = re.findall(r'WB request (\d+) at stats (\d+) SOF (\d+) next image (\d+)', p.stderr)
    print('schedule (request, stats, SOF, next) relative to first frame',
          [(int(r), int(s) - seq[0], int(t) - seq[0], int(u) - seq[0]) for r, s, t, u in events])
    applied = [next((n for k, n in reversed(ack) if k <= frame), 0) for frame in seq]
    chroma = []
    for f in files:
        assert f.stat().st_size == 1920 * 1088 * 3 // 2
        with f.open('rb') as raw:
            raw.seek(1920 * 1088)
            uv = raw.read()
        f.unlink()
        chroma.append((sum(uv[::32]) - sum(uv[1::32])) / len(uv[::32]))
    expected = [n for n, length in bursts for _ in range(length)]
    print('requests', runs(expected), 'metadata', runs(meta), 'ack', runs(applied))
    # Fit the two clusters on the middle of stable runs. Include transitions
    # and single-frame requests in the comparison, never in the fit.
    steady = [j for j in range(2, count - 2) if len(set(expected[j-2:j+3])) == 1]
    centers = {n: statistics.median(chroma[j] for j in steady if expected[j] == n)
               for n in (1, 5)}
    observed = [min(centers, key=lambda n: abs(c - centers[n])) for c in chroma]
    spread = max(abs(chroma[j] - centers[expected[j]]) for j in steady)
    separation = abs(centers[1] - centers[5])
    print('chroma separation and max steady deviation', round(separation, 3), round(spread, 3))
    print('image', runs(observed))
    assert separation > max(.1, spread * 4), 'Ambiguous image'
    assert observed == applied == meta == expected, 'Timing mismatch'
