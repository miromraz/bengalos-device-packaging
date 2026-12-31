#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""GIFs from drawn viewfinder pictures: size, turn, colours, speed and number of pictures. Needs ffmpeg and no camera."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'photos'))
import gif

W, H = 1440, 1080
ROW = 1472      # with a gap


def picture(level):
    """The corner at the top left of the sensor's picture is bright, the rest is a reddish grey."""
    rows = [(bytes([235]) * 360 + bytes([level]) * (W - 360) if y < 270 else bytes([level]) * W) + bytes(ROW - W) for y in range(H)]
    return b''.join(rows) + (bytes([110, 160]) * (W // 2) + bytes(ROW - W)) * (H // 2) + bytes(4096)


with tempfile.TemporaryDirectory() as folder:
    pictures = [picture(level) for level in (60, 120)]
    for word, mirrored, corner in ((1, False, (0, 0)), (6, False, (1, 0)), (3, False, (1, 1)), (8, False, (0, 1)), (8, True, (1, 1))):
        for part, size in (((1440, 1080), (640, 480)), ((1440, 648), (640, 288))):
            output = Path(folder) / 'new' / f'{word}{mirrored}{part[1]}.gif'
            moving = gif.Gif(output, part, word, mirrored)
            for n in range(6):
                moving.next = 0
                moving.look(pictures[n % 2], W, H, (0, ROW, ROW * H, ROW))
            moving.look(pictures[0], W, H, (0, ROW, ROW * H, ROW))      # too soon
            assert moving.finish() == output and moving.count == 6
            moving.look(pictures[0], W, H, (0, ROW, ROW * H, ROW))      # too late
            about = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-count_frames', '-show_streams', '-of', 'json', output]))['streams'][0]
            want = size if word in (1, 3) else size[::-1]
            assert (about['width'], about['height'], about['nb_read_frames'], about['r_frame_rate']) == (*want, '6', '5/1'), about
            data = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', output, '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'])
            wide, high = want
            assert output.stat().st_mode & 0o777 == 0o600 and b'NETSCAPE2.0' in output.read_bytes()[:900]
            for frame, level in ((0, 60), (1, 120), (5, 120)):
                def spot(x, y):
                    at = (frame * wide * high + min(high - 3, y) * wide + min(wide - 3, x)) * 3
                    return data[at:at + 3]
                red, green, blue = spot(wide // 2, high // 2)
                # full range, as in a JPEG: red = Y + 1.402 (Cr - 128)
                assert abs(red - level - 45) < 12 and abs(blue - level + 32) < 12, (frame, red, green, blue)
                if part == (1440, 1080):
                    bright = [(x, y) for x in (0, 1) for y in (0, 1) if min(spot(x * wide + 2, y * high + 2)) > 180]
                    assert bright == [corner], (word, mirrored, bright)
    long = gif.Gif(Path(folder) / 'long.gif', (1440, 1080), 6, False)
    for _ in range(40):
        long.next = 0
        long.look(pictures[0], W, H, (0, ROW, ROW * H, ROW))
    start = time.monotonic()
    assert long.finish() and long.count == 30
    assert gif.Gif(Path(folder) / 'none.gif', (1440, 1080), 6, False).finish() is None
    assert sorted(p.name for p in Path(folder).iterdir()) == ['long.gif', 'new']
print('ok')
