#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Quick take from drawn viewfinder pictures: size, turn, colours, sound and length. Needs GStreamer, x264 and ffmpeg, no camera and no microphone."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

A52Q = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(A52Q / 'photos'), str(A52Q / 'recording')]
import clip

if len(sys.argv) > 1:       # the recorder, with parts that a computer has
    clip.SOUND = 'audiotestsrc is-live=true ! audio/x-raw,rate=48000,channels=2 ! queue ! audioconvert ! avenc_aac ! aacparse ! queue name=sound ! mux.'
    clip.ENCODER = 'x264enc tune=zerolatency speed-preset=ultrafast'
    clip.main()
    raise SystemExit

clip.PROGRAM = __file__
W, H, ROW = 1440, 1080, 1472
# The corner at the top left of the sensor's picture is bright, the rest is a reddish grey.
rows = [(bytes([235]) * 360 + bytes([90]) * (W - 360) if y < 270 else bytes([90]) * W) + bytes(ROW - W) for y in range(H)]
picture = b''.join(rows) + (bytes([110, 160]) * (W // 2) + bytes(ROW - W)) * (H // 2) + bytes(4096)

with tempfile.TemporaryDirectory() as folder:
    for word, mirrored, corner, part in ((6, False, (1, 0), (1440, 1080)), (8, True, (1, 1), (1440, 1080)), (1, False, None, (1440, 810))):
        output = Path(folder) / 'new' / f'{word}.mp4'
        recorder = clip.ready()      # the finger goes down, a clip begins half a second later
        time.sleep(.5)
        taking = clip.Clip(output, part, word, mirrored, ['-metadata', 'location=+48.8584+002.2945/'], recorder)
        start = time.monotonic()
        for n in range(75):
            time.sleep(max(0, start + n / 30 - time.monotonic()))
            # Every third one arrives late, and the file has to have the camera's time all the same.
            clip.camera_view.moment = round((start + n / 30 - .08) * 1e9)
            time.sleep(.02 * (n % 3 == 0))
            taking.look(picture, W, H, (0, ROW, ROW * H, ROW))
        assert taking.count == '0:02' and not taking.over
        assert taking.finish() == output and output.stat().st_mode & 0o777 == 0o600
        assert [f.name for f in output.parent.iterdir() if f.name.startswith('.')] == []
        about = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-count_packets', '-show_streams', '-show_format', '-of', 'json', output]))
        video, sound = about['streams']
        print(word, video['width'], video['height'], video['nb_read_packets'], video['duration'], sound['duration'], video.get('color_range'), video['start_time'], sound['start_time'])
        assert (video['width'], video['height'], video['color_range'], video['color_space']) == (*part, 'pc', 'smpte170m')
        assert int(video['nb_read_packets']) == 75 and abs(float(video['duration']) - float(sound['start_time']) - float(sound['duration'])) < .15      # the sound begins a little later
        assert abs(float(video['start_time'])) < .03 and float(sound['start_time']) < .25 and '+48.8584+002.2945/' in about['format']['tags'].values()
        times = list(map(float, subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v', '-show_entries', 'packet=pts_time', '-of', 'csv=p=0', output], text=True).split()))
        assert all(.031 < b - a < .036 for a, b in zip(times, times[1:])), times
        data = subprocess.check_output(['ffmpeg', '-v', 'error', '-ss', '1', '-i', output, '-frames:v', '1', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'])
        wide, high = part if word in (1, 3) else part[::-1]
        assert len(data) == wide * high * 3
        def spot(x, y):
            at = (min(high - 20, y) * wide + min(wide - 20, x)) * 3
            return data[at:at + 3]
        red, _, blue = spot(wide // 2, high // 2)
        assert abs(red - 135) < 12 and abs(blue - 58) < 12, (red, blue)
        if corner:
            assert [(x, y) for x in (0, 1) for y in (0, 1) if min(spot(x * wide + 20, y * high + 20)) > 180] == [corner]
    class Dark:
        """In place of a filter, which needs a graphics chip"""
        def apply_nv12(self, path, width, height):
            with open(path, 'r+b') as photo:
                assert photo.seek(0, 2) == width * height * 3 // 2 == 1536 * 1088 * 3 // 2
                photo.seek(0)
                photo.write(bytes([20]) * width * height)
    shaded, start = clip.Clip(Path(folder) / 'dark.mp4', (1440, 1080), 1, False, look=Dark()), time.monotonic()
    for n in range(20):
        time.sleep(max(0, start + n / 30 - time.monotonic()))
        clip.camera_view.moment = round((start + n / 30 - .08) * 1e9)
        shaded.look(picture, W, H, (0, ROW, ROW * H, ROW))
    light = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', shaded.finish(), '-pix_fmt', 'gray', '-f', 'rawvideo', '-'])
    assert len(light) == 20 * W * H and max(light[::997]) < 30, 'the filter is not in the clip'
    # Shorter than the recorder needs to start. Nothing of it gets lost.
    brief, start = clip.Clip(Path(folder) / 'brief.mp4', (1440, 1080), 1, False), time.monotonic()
    for n in range(8):
        time.sleep(max(0, start + n / 30 - time.monotonic()))
        clip.camera_view.moment = round((start + n / 30 - .08) * 1e9)
        brief.look(picture, W, H, (0, ROW, ROW * H, ROW))
    times = subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v', '-show_entries', 'packet=pts_time', '-of', 'csv=p=0', brief.finish()], text=True).split()
    assert len(times) == 8 and float(times[0]) < .03, times
    # Three pictures in each time of a file, as after a wait
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=d=1:r=30', '-c:v', 'libx264', '-bf', '0', '-bsf:v', 'setts=ts=floor(N/3)*100:time_base=1/1000',
                    f'{folder}/same.mkv'], check=True)
    subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-copyts', '-i', f'{folder}/same.mkv', '-c', 'copy', '-bsf:v', clip.APART, f'{folder}/apart.mp4'], check=True)
    times = subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'packet=pts_time', '-of', 'csv=p=0', f'{folder}/apart.mp4'], text=True).split()
    assert len(set(times)) == 30, times
    empty = clip.Clip(Path(folder) / 'none.mp4', (1440, 1080), 1, False)
    assert empty.finish() is None and not (Path(folder) / 'none.mp4').exists()
print('ok')
