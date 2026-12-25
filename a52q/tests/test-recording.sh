#!/bin/bash
# Host checks. Delay the synthetic camera relative to the mic.
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
src=$(realpath "$(dirname "$0")/../recording")
dir=$(mktemp -d)
trap 'rm -rf -- "$dir"' EXIT
cd "$dir"
python3 "$src/gst_run.py" 'fakesrc num-buffers=1 ! fakesink'
python3 "$src/gst_run.py" 'fakesrc is-live=true ! fakesink' 0.1
for pipe in 'fakesrc ! nonexistent ! fakesink' 'filesrc location=/nonexistent/file ! fakesink' 'fakesrc num-buffers=4 ! identity error-after=2 ! fakesink'; do
    if python3 "$src/gst_run.py" "$pipe" >err 2>&1; then exit 1; fi
    grep RuntimeError: err
done
ffmpeg -v error -f lavfi -i color=size=1920x1088:rate=30:duration=2 \
    -f lavfi -i anullsrc=r=48000:cl=stereo:d=4 -vf setpts=PTS+1/TB \
    -c:v libx264 -preset ultrafast -threads 2 -c:a aac capture.mkv
PYTHONPATH="$src" python3 - "$src/a52-record" <<'PY'
import runpy, sys
from pathlib import Path
rec = runpy.run_path(sys.argv[1])
rec['finish'](1080, 1)
for fn, args in [(rec['finish'], (1080, 4)), (rec['record'], (Path('clip.mp4'), 1080, 2)),
                 (rec['record'], (Path('new.mp4'), 1080, 0))]:
    try:
        fn(*args)
    except ValueError:
        continue
    raise AssertionError(args)
PY
ffmpeg -v error -xerror -threads 2 -i clip.mp4 -fps_mode passthrough -enc_time_base:v demux -f null -
