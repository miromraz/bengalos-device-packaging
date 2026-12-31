"""Control an optional, device-local gyro recorder without loading its libraries."""
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess as sp
import sys
import time

HELPER = Path.home() / '.local/lib/a52-vdis/record.py'
SUPER = Path.home() / '.local/lib/a52-vdis-super/record.py'  # Super Steady
SIZE = 144 * 256 * 3


def available(camera='main'):
    return camera in ('main', 'wide') and (SUPER if camera == 'wide' else HELPER).is_file()


def hyperlapse_available():
    return available() and HELPER.with_name('hyperlapse-v1').is_file()


def speeds_available():
    """8x to 64x"""
    return hyperlapse_available() and HELPER.with_name('hyperlapse-speeds-v1').is_file()


def auto_available():
    return hyperlapse_available() and HELPER.with_name('hyperlapse-auto-v1').is_file()


def night_available():
    return hyperlapse_available() and HELPER.with_name('hyperlapse-night-v1').is_file()


def night_frames(data, count):
    # First output combines two inputs. Further outputs consume four each.
    expected, tail = divmod(count + 2, 4)
    matches = re.findall(rb'^night (\d+) groups (\d+) tail Y ((?:\d+\.\d+ ){3})'
                         rb'delta (\d+\.\d+ \d+\.\d+)$', data, re.M)
    exposures = re.findall(rb'^night exposure (\d+) us mean$', data, re.M)
    if (len(matches) != 1 or tuple(map(int, matches[0][:2])) != (expected, tail)
            or len(exposures) != 1 or not 0 < int(exposures[0]) <= 34000):
        raise ValueError('Incomplete Night Hyperlapse merge')
    levels, changes = (list(map(float, field.split())) for field in matches[0][2:])
    if any(v > 255 for v in levels + changes) or levels[2] < levels[1]:
        raise ValueError('Invalid Night Hyperlapse levels')
    print('Night Hyperlapse', expected, 'groups, tail', tail, 'mean us', int(exposures[0]),
          'Y input merged output', *levels, 'delta input merged', *changes)
    return expected


def selected_frames(data, count):
    # Replay the worker's next-frame decisions. Require a complete chain
    # from frame zero to the last possible selection, including early stops.
    choices = [line.split() for line in data.splitlines() if line.startswith(b'auto ')]
    index = 0
    rates = {4: 0, 8: 0, 16: 0}
    for _, source, step in choices:
        stride = int(step)
        if (int(source) != index or index >= count or stride not in rates
                or (index < 30 and stride != 4)):
            raise ValueError('Invalid automatic Hyperlapse selection')
        rates[stride] += 1
        index += stride
    if not choices or index < count:
        raise ValueError('Incomplete automatic Hyperlapse selection')
    print('Automatic Hyperlapse selections', *(f'{rate}x={n}' for rate, n in rates.items()))
    return len(choices)


def longest(camera='main'):
    """Seconds. Recorders from before 31 December 2026 stop after a minute."""
    return 8 * 3600 if (SUPER if camera == 'wide' else HELPER).with_name('long-v1').is_file() else 60


def target_frames(seconds, on_frame, hyperlapse):
    # Only ordinary CLI video needs two extra frames for audio trimming.
    return seconds * 30 + (0 if on_frame or hyperlapse else 2)


def drive(child, view, seconds, on_frame, stop, hyperlapse=False, ahead=9):
    deadline = time.monotonic() + seconds + 25
    sent = False
    while True:
        if stop and stop.is_set() and not sent:
            try:
                view.sendall(b'S')
            except (BrokenPipeError, ConnectionResetError):
                pass  # The worker may already be draining at the time limit.
            deadline = min(deadline, time.monotonic() + 10)
            sent = True
        if time.monotonic() > deadline:
            raise TimeoutError('Gyro recorder did not finish')
        try:
            frame = view.recv(SIZE + 1, socket.MSG_DONTWAIT)
        except (BlockingIOError, ConnectionResetError):
            frame = None
        if frame:
            if len(frame) != SIZE:
                raise ValueError('Invalid gyro preview')
            if on_frame and not sent:
                on_frame(frame)
        try:
            data, _ = child.communicate(timeout=.04)
            break
        except sp.TimeoutExpired:
            continue
    if child.returncode or b'LIVE PASS' not in data.splitlines():
        raise RuntimeError('Gyro recording failed')
    pts = [int(x)/1e9 for x in re.findall(rb'^encode \d+ (\d+)$', data, re.M)]
    report = re.search(rb'^(\d+) inputs \d+ projections (\d+) crops (\d+) warps (\d+) outputs ', data, re.M)
    if not report:
        raise ValueError('Missing gyro recording results')
    inputs, crops, warps, count = map(int, report.groups())
    target = target_frames(seconds, on_frame, hyperlapse)
    expected = count
    if hyperlapse == 'auto':
        expected = selected_frames(data, count)
    elif hyperlapse == 'night':
        expected = night_frames(data, count)
    elif hyperlapse:
        expected = -(-count // int(hyperlapse[1:]))
    if hyperlapse:
        summary = f'hyperlapse {count} sources {expected} encoded'.encode()
        if summary not in data.splitlines() or any(abs(t - i / 30) > 1e-8 for i, t in enumerate(pts)):
            raise ValueError('Hyperlapse frame selection or timing failed')
    if (expected != len(pts) or crops + warps != count or inputs != count + ahead
            or not 2 <= count <= target or (count != target and not sent)):
        raise ValueError('Incomplete gyro recording')
    print(f'Gyro video {inputs} inputs, {crops} crops, {warps} warps, {count} outputs')
    return pts


def capture(raw, seconds, on_frame, stop, hyperlapse=False, camera='main'):
    if stop and stop.is_set():
        return False
    target = target_frames(seconds, on_frame, hyperlapse)
    view, remote = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with view, remote:
        fds = raw.fileno(), remote.fileno()
        mode = []
        if hyperlapse:
            mode.append('--hyperlapse' if hyperlapse == 'x4' else f'--hyperlapse={hyperlapse[1:]}' if hyperlapse[0] == 'x'
                        else f'--{hyperlapse}-hyperlapse')
        with sp.Popen([sys.executable, '-IB', SUPER if camera == 'wide' else HELPER, str(target), *map(str, fds), *mode],
                      env=dict(os.environ, LIBCAMERA_CAMSS_FACE_DETECT='0'),
                      pass_fds=fds, stdin=sp.DEVNULL, stdout=sp.PIPE, start_new_session=True) as child:
            remote.close()
            try:
                # Pictures the library looks ahead, plus one
                pts = drive(child, view, seconds, on_frame, stop, hyperlapse, 20 if camera == 'wide' else 9)
            finally:
                if child.poll() is None:
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
    if len(pts) < (2 if hyperlapse else 10):
        return False
    packets = json.loads(sp.check_output([
        'ffprobe', '-v', 'error', '-f', 'matroska', '-protocol_whitelist', 'file',
        '-select_streams', 'v:0', '-show_entries', 'packet=pts_time', '-of', 'json',
        raw.name], timeout=10 + len(pts) // 1000))['packets']
    if len(packets) != len(pts):
        raise ValueError('Encoder dropped gyro frames')
    error = max(abs(float(p['pts_time']) - t) for p, t in zip(packets, pts))
    if error > .0011:
        raise ValueError('Gyro frame timestamps changed')
    print(f'Gyro timestamp error at most {error * 1000:.3f} ms')
    return True
