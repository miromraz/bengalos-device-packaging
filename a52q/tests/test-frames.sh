#!/bin/bash
# Host only. Check the seek against a complete sequential decode of a moving pattern.
set -euo pipefail
export PYTHONPATH=$(realpath "$(dirname "$0")/../recording")
export PYTHONDONTWRITEBYTECODE=1
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
ffmpeg -nostdin -v error -f lavfi -i testsrc2=size=480x272:rate=30:duration=2 \
    -vf "select='not(eq(mod(n,7),2))',setpts=PTS+0.125/TB" -fps_mode passthrough \
    -threads 2 -c:v libx264 -bf 2 -g 12 'moving clip.mp4'
ffmpeg -nostdin -v error -display_rotation:v:0 -90 -i 'moving clip.mp4' -copyts -c copy portrait.mp4
ffmpeg -nostdin -v error -threads 3 -i portrait.mp4 -filter_threads 2 \
    -fps_mode passthrough -c:v mjpeg -pix_fmt yuvj420p -threads 2 -q:v 2 '%04d.jpg'
python3 - <<'PY'
from pathlib import Path
from frames import Frames, save_photo

f = Frames('portrait.mp4')
assert (f.width, f.height) == (272, 480)
assert len(f.pts) == len(list(Path('.').glob('*.jpg'))) == 51
assert f.seconds(0) == 0 and f.pts[0] > 0
assert len(set(b - a for a, b in zip(f.pts, f.pts[1:]))) > 1
for i in [0, 1, 2, 10, 11, 12, 13, 36, 49, 50]:
    picture = f.jpeg(i)
    assert picture == Path(f'{i+1:04d}.jpg').read_bytes(), i
print('PASS ten exact matches with reordered variable-rate frames, offset and rotation')
out = Path('photos')
a = save_photo(out, f.path, 50, picture)
b = save_photo(out, f.path, 50, picture)
assert a != b and a.read_bytes() == b.read_bytes() == picture
assert a.stat().st_mode & 0o777 == 0o600 and len(list(out.iterdir())) == 2
for i in (-1, 51):
    try:
        f.jpeg(i)
    except IndexError:
        continue
    raise AssertionError('Accepted out-of-range frame')
f.path.write_bytes(b'bad')
for attempt in (lambda: f.jpeg(0), lambda: Frames(f.path), lambda: Frames(a)):
    try:
        attempt()
    except ValueError:
        continue
    raise AssertionError('Accepted changed or unsupported input')
print('PASS collisions, permissions, bounds and changed or invalid files')
PY
