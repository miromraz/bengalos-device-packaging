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
PYTHONPATH="$src" python3 - <<'PY'

from pathlib import Path
import recorder
import json
import subprocess

import os
# Limits are inclusive at ffprobe precision, even on a busy start or stop.
recorder.check_track_times((0, 1.95), (.025, 2.), 2)
for video, audio in [((0, 2), (.025001, 2)), ((0, 2), (0, 1.949999)),
                     ((0, 2), (0, 2.050001)), ((0, 1.949999), (0, 1.949999)),
                     ((-.013, 2), (.013, 2)), ((0, 2.025), (0, 1.974999))]:
    try:
        recorder.check_track_times(video, audio, 2)
    except ValueError:
        pass
    else:
        raise AssertionError(audio)

recorder.configure()
assert os.environ['LIBCAMERA_CAMSS_CAMERAS'] == 'front,uw,macro'
assert os.environ['LIBCAMERA_CAMSS_FRAME_DURATION'] == '1'
assert os.environ['LIBCAMERA_CAMSS_USE'] == 'video'
assert os.environ['A52Q_TUNING_VARIANT'] == 'samsung'
assert len(set(path for name, path in recorder.CAMERAS.values())) == 4
for lens, (_, path) in recorder.CAMERAS.items():
    pipeline = recorder.pipeline(1080, live=True, camera=lens)
    assert 'camera-name="/base/soc@0/' + path + '"' in pipeline
    assert ('video-direction=horiz' in pipeline) == (lens == 'front')
    encode = pipeline.split('split. ! queue ! ')[1]
    assert 'videoflip' not in encode and 'v4l2h264enc' in encode
    assert 'videoflip' not in recorder.pipeline(1080, camera=lens)
    if lens == 'main':
        continue
    for height, point in ((2160, None), (1080, [3200, 1, 2])):
        if lens == 'wide' and height == 2160:
            assert 'width=3840,height=2176' in recorder.pipeline(height, camera=lens)
            continue
        try:
            recorder.pipeline(height, point=point, camera=lens)
        except ValueError:
            continue
        raise AssertionError('unsupported option for ' + lens)
for camera, expected in (('front', 90), ('wide', -90)):
    recorder.finish(1080, None, camera=camera)
    media = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-select_streams', 'v', '-show_entries',
        'stream_side_data=rotation', '-of', 'json', 'clip.mp4']))
    assert media['streams'][0]['side_data_list'][0]['rotation'] == expected
    Path('clip.mp4').unlink()
print('PASS lens paths, encoder isolation and portrait tags')
recorder.finish(1080, 1)
for fn, args in [(recorder.finish, (1080, 4)), (recorder.record, (Path('clip.mp4'), 1080, 2)),
                 (recorder.record, (Path('new.mp4'), 1080, 0))]:
    try:
        fn(*args)
    except ValueError:
        continue
    raise AssertionError(args)

# The automatic endpoint must reach the remux even if its floating-point
# reconstruction would exceed the last packet time by a fraction of a tick.
from unittest.mock import patch
media = ({'width': 1920, 'height': 1088, 'codec_name': 'h264'}, (1.009, 5.015), (0.0, 5.020))
with patch.object(recorder, 'probe', return_value=media), \
        patch.object(recorder.subprocess, 'run', side_effect=InterruptedError):
    try:
        recorder.finish(1080, None)
    except InterruptedError:
        pass
    else:
        raise AssertionError('Remux was skipped')
PY
ffmpeg -v error -xerror -threads 2 -i clip.mp4 -fps_mode passthrough -enc_time_base:v demux -f null -

# A nonzero Matroska start used to lose the first 30 frames on the A52.
ffmpeg -nostdin -v error -f lavfi -i color=size=1920x1088:rate=30:duration=2.4 \
    -f lavfi -i anullsrc=r=48000:cl=stereo:d=4 -vf setpts=PTS+1.5/TB \
    -c:v libx264 -preset ultrafast -threads 2 -g 30 -output_ts_offset 0.15 -c:a aac delayed.mkv
PYTHONPATH="$src" python3 - <<'PY'
from pathlib import Path
import recorder

_, before, audio = recorder.probe('delayed.mkv')
assert audio[0] > 0.1 and before[2] == 72
for seconds, count in [(None, 72), (1, 30)]:
    Path('clip.mp4').unlink()
    recorder.finish(1080, seconds, capture='delayed.mkv')
    _, video, audio = recorder.probe('clip.mp4')
    assert video[0] == 0 and video[2] == count, video
PY
