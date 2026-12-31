# SPDX-License-Identifier: GPL-3.0-or-later
"""Pick up to three distinct moments from a newly saved A52 1080p recording."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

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
    return rank_photos(analyse(samples))


def analyse(samples):
    """Each sample contains a presentation-order frame index, time and luma plane."""
    ranked = []
    for index, seconds, image in samples:
        score, blocks = measure(image)
        ranked.append((score, index, seconds, blocks))
    return ranked


def rank_photos(rows):
    ranked = list(rows)
    ranked.sort(key=lambda row: -row[0])
    selected = []
    for row in ranked:
        if len(selected) == 3 or row[0] < .35 * ranked[0][0]:
            break
        if all(abs(row[2] - other[2]) >= 1 and distinct(row[3], other[3]) for other in selected):
            selected.append(row)
    return [row[1] for row in selected]


def samples_for(video):
    if (video.width, video.height) not in ((1080, 1920), (1920, 1080)) or not 1 <= len(video.pts) <= LIMIT:
        raise ValueError('Expected a short A52 clip')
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
    return analyse((index, video.seconds(index), result.stdout[n*size:(n+1)*size])
                  for n, index in enumerate(indices))


def replay_start(samples, duration, best):
    """Choose 1.5 s of sustained motion, ignoring global brightness changes."""
    if duration < 1.6:
        return None
    if duration > 17:
        raise ValueError('Unexpected Single Take duration')
    changes = []
    for (_, t, a), (_, end, b) in zip(samples, samples[1:]):
        if not 0 < end - t <= .6:
            continue
        # The coarse luma map damps noise. Cap one-off cuts and flashes.
        delta = [x-y for x, y in zip(a, b)]
        bias = sum(delta) / len(delta)
        strength = sum(min(48, abs(x-bias)) for x in delta) / len(delta)
        changes.append(((t+end)/2, min(12, max(0, strength-2))))
    # Reject isolated spikes by requiring support from adjacent measurements.
    def rank(centre):
        activity = [v * (1 - abs(t-centre)/.8) for t, v in changes if abs(t-centre) < .75]
        sustained = sum(activity) - max(activity, default=0)
        return sustained, -abs(centre-best)

    # Leave room for the first frame after a cut and the final fps sample.
    candidates = [max(.75, min(duration-.85, t)) for _, t, _ in samples]
    return round(max(candidates, key=rank) - .75, 6)


def check_replay(path):
    fields = ('stream=codec_name,width,height:stream_side_data=rotation:'
              'packet=pts_time,dts_time,duration_time,flags,data_hash')
    result = subprocess.run([
        'ffprobe', '-v', 'error', '-show_entries', fields, '-show_data_hash', 'sha256',
        '-of', 'json', '-protocol_whitelist', 'file', '-f', 'mov', '-i', path,
    ], check=True, capture_output=True, timeout=12)
    info = json.loads(result.stdout)
    stream, = info['streams']
    packets = info['packets']
    if ((stream['codec_name'], *sorted((stream['width'], stream['height']))) != ('h264', 1080, 1920)
            or any(d.get('rotation', 0) for d in stream.get('side_data_list', []))
            or len(packets) != 135):
        raise ValueError('Unexpected replay format')
    for i, p in enumerate(packets):
        if (any(abs(float(p[key])-i/30) > .0001 for key in ('pts_time','dts_time'))
                or abs(float(p['duration_time'])-1/30) > .0001
                or (i % 45 == 0 and 'K' not in p['flags'])
                or p['data_hash'] != packets[i % 45]['data_hash']):
            raise ValueError('Replay timing or content mismatch')


def save_replay(video, start):
    """Encode the chosen portrait section once, then remux three exact copies."""
    if video.identity() != video.original:
        raise ValueError('Source changed before replay')
    folder = video.path.parent
    with tempfile.TemporaryDirectory(dir=folder, prefix='.a52-replay-') as tmp:
        section = Path(tmp) / 'section.mp4'
        edited = Path(tmp) / 'replay.mp4'
        cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror']
        filters = f'setpts=PTS-STARTPTS,trim=start={start:.6f},setpts=PTS-STARTPTS,fps=30'
        subprocess.run([
            *cmd, '-threads', '2', *video.input, '-map', '0:v:0', '-map_metadata', '-1',
            '-map_chapters', '-1', '-an', '-sn', '-dn', '-filter_threads', '1',
            '-vf', filters, '-frames:v', '45', '-pix_fmt', 'yuv420p',
            '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '18', '-bf', '0',
            '-threads', '2', section,
        ], check=True, capture_output=True, timeout=35)
        subprocess.run([
            *cmd, '-stream_loop', '2', '-i', section, '-map', '0:v:0', '-c:v', 'copy',
            '-movflags', '+faststart', edited,
        ], check=True, capture_output=True, timeout=12)
        check_replay(edited)
        edited.chmod(0o600)
        with edited.open('rb') as fp:
            os.fsync(fp.fileno())
        if video.identity() != video.original:
            raise ValueError('Source changed during replay')
        for n in range(1000):
            suffix = f'-{n}' if n else ''
            dest = folder / f'{video.path.stem[:48]}-replay{suffix}.mp4'
            try:
                os.link(edited, dest)
                return dest
            except FileExistsError:
                continue
        raise FileExistsError('Too many replays with the same name')


class ReplayError(Exception):
    """The recording and selected photos are already saved."""


def save(clip, folder, include_replay=False):
    """Yield each successful save so a later storage error preserves earlier results."""
    video = Frames(clip)
    rows = samples_for(video)
    picks = rank_photos(rows)
    for position, index in enumerate(picks):
        label = 'best' if position == 0 else 'moment'
        yield save_photo(folder, f'{clip.stem}-{label}.mp4', index, video.jpeg(index))
    yield save_photo(folder, f'{clip.stem}-mono.mp4', picks[0], video.jpeg(picks[0], monochrome=True))
    if include_replay:
        try:
            start = replay_start([(i, t, blocks) for _, i, t, blocks in rows],
                                 video.seconds(len(video.pts)-1), video.seconds(picks[0]))
            if start is not None:
                yield save_replay(video, start)
        except Exception as exc:
            raise ReplayError('Could not create replay') from exc
