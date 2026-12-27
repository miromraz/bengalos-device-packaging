# SPDX-License-Identifier: GPL-3.0-or-later
"""Pick up to three distinct moments from a newly saved A52 1080p recording."""
import subprocess

from frames import Frames, save_photo

WIDTH, HEIGHT = 160, 90
STEP = 8
LIMIT = 480


def measure(image):
    """Reward crisp edges and useful midtones. Limit the effect of sensor noise."""
    detail = 0
    for y in range(WIDTH, len(image) - WIDTH, WIDTH):
        for i in range(y + 1, y + WIDTH - 1):
            lap = abs(4 * image[i] - image[i-1] - image[i+1] - image[i-WIDTH] - image[i+WIDTH])
            detail += min(96, max(0, lap - 6))
    clipped = sum(x < 12 or x > 243 for x in image) / len(image)
    exposure = 1 - abs(sum(image) / len(image) - 120) / 180
    score = (detail / len(image) + 2) * exposure * (1 - .85 * clipped)
    # A coarse luminance map ignores small changes in sensor noise.
    blocks = []
    for y in range(0, HEIGHT, 10):
        for x in range(0, WIDTH, 10):
            start = y * WIDTH + x
            blocks.append(sum(sum(image[i:i+10]) for i in range(
                start, start + WIDTH * 10, WIDTH)) / 100)
    return score, blocks


def distinct(a, b):
    # Reject exposure changes alone, even for a long take.
    delta = [x - y for x, y in zip(a, b)]
    offset = sum(delta) / len(delta)
    return sum(abs(x - offset) for x in delta) / len(delta) >= 8


def choose(samples):
    """Each sample contains a presentation-order frame index, time and luma plane."""
    ranked = []
    for index, seconds, image in samples:
        score, blocks = measure(image)
        ranked.append((score, index, seconds, blocks))
    ranked.sort(key=lambda row: -row[0])
    selected = []
    for row in ranked:
        if len(selected) == 3 or row[0] < .35 * ranked[0][0]:
            break
        if all(abs(row[2] - other[2]) >= 1 and distinct(row[3], other[3]) for other in selected):
            selected.append(row)
    return [row[1] for row in selected]


def moments(video):
    if (video.width, video.height) != (1080, 1920) or not 1 <= len(video.pts) <= LIMIT:
        raise ValueError('Expected a short portrait A52 clip')
    # One sequential decode, without rotation. Rotation is applied when writing
    # the full-size JPEG. Preserve the frame numbers through variable cadence.
    result = subprocess.run([
        'ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-threads', '2', '-noautorotate',
        *video.input, '-map', '0:v:0', '-an', '-sn', '-dn', '-filter_threads', '1',
        '-vf', f"select='not(mod(n,{STEP}))',scale={WIDTH}:{HEIGHT}:flags=area,format=gray",
        '-frames:v', str(LIMIT // STEP + 1), '-fps_mode', 'passthrough',
        '-c:v', 'rawvideo', '-threads', '1', '-f', 'rawvideo', 'pipe:1'
    ], capture_output=True, check=True, timeout=30)
    indices = range(0, len(video.pts), STEP)
    size = WIDTH * HEIGHT
    if len(result.stdout) != len(indices) * size or video.identity() != video.original:
        raise ValueError('Video frames changed during selection')
    return choose((index, video.seconds(index), result.stdout[n*size:(n+1)*size])
                  for n, index in enumerate(indices))


def save(clip, folder):
    """Yield each successful save so a later storage error preserves earlier results."""
    video = Frames(clip)
    picks = moments(video)
    for position, index in enumerate(picks):
        label = 'best' if position == 0 else 'moment'
        yield save_photo(folder, f'{clip.stem}-{label}.mp4', index, video.jpeg(index))
    yield save_photo(folder, f'{clip.stem}-mono.mp4', picks[0], video.jpeg(picks[0], monochrome=True))
