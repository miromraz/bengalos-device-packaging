"""One isolated high-speed camera session, using the same EOS and preview runner."""
import os
from pathlib import Path
import re
import resource
import select
import socket
import subprocess as sp
import sys
import time

import gst_run
import gyro_record

# Visible height, playback rate, target Mb/s, AVC level, capture + remux bytes/s.
MODES = {60: (1080, 60, 28, '4.2', 8_000_000),
         120: (720, 30, 12, '4.2', 4_000_000), 240: (720, 30, 12, '5.1', 4_000_000)}
RATES = {'main': (60, 240), 'front': (60, 120)}
SLOW = (120, 240)
# The encoder holds the camera buffers while it starts. At 240 fps that lost
# one to four pictures before the 42nd in 5 of 22 starts on the phone.
# Record a lead-in, whole 30-picture GOPs, and cut it off at the keyframe.
LEAD = {60: 0, 120: 90, 240: 90}
LABELS = {60: '1080p60', 120: 'Slow 4×', 240: 'Slow 8×'}
PARAMS = Path('/sys/module/qcom_camss/parameters')


def environment(fps, front=False):
    env = dict(os.environ, LIBCAMERA_CAMSS_FRAME_DURATION='1', LIBCAMERA_CAMSS_HFR=str(fps),
               LIBCAMERA_CAMSS_FACE_DETECT='0')
    # cam and the capture worker run in their own processes.
    runtime = Path(__file__).resolve().parent / 'snap'
    if (runtime / 'libcamera.so.0.7').is_file():
        env.update(LD_LIBRARY_PATH=str(runtime), GST_PLUGIN_PATH_1_0=str(runtime),
                   LIBCAMERA_IPA_MODULE_PATH=str(runtime / 'ipa'), LIBCAMERA_IPA_PROXY_PATH=str(runtime))
    if (runtime / 'config').is_dir():
        env['LIBCAMERA_IPA_CONFIG_PATH'] = str(runtime / 'config')
    # Main at 60 has stock's exposure, focus, tuning and noise reduction as ordinary video.
    # A library or service without that mode records as before.
    if fps == 60 and not front:
        env.update(LIBCAMERA_CAMSS_USE='video', A52Q_TUNING_VARIANT='samsung', LIBCAMERA_CAMSS_TINTLESS='1')
    if front:
        env['LIBCAMERA_CAMSS_CAMERAS'] = 'front'
    else:
        env.pop('LIBCAMERA_CAMSS_CAMERAS', None)
    return env


def available(fps, camera):
    # The normal route also offers 1920x1088. Require the distinct HFR size
    # list and strict approval of the padded format, without starting a stream.
    try:
        if not (PARAMS / 'titan170_dual_ife').exists() or (
                PARAMS / 'titan170_pix_direct').read_text().strip() != 'Y':
            return False
        width, padded = (1920, 1088) if fps == 60 else (1280, 736)
        stream = f'role=video,width={width},height={padded},pixelformat=NV12'
        info = sp.check_output(['cam', '-c', camera, '-s', stream, '--strict-formats', '--info'],
                               stderr=sp.DEVNULL, env=environment(fps, camera.endswith('/camera@1a')), timeout=5, text=True)
        sizes = set(re.findall(r'^\s*- (\d+x\d+)$', info, re.M))
        # Normal PIX also lists both 720 sizes. A 120 fps probe must
        # only accept the dedicated two-size Front route.
        if fps == 120:
            return camera.endswith('/camera@1a') and sizes == {'1280x720', '1280x736'}
        return {f'{width}x{padded}', '1440x810' if fps == 60 else '1280x720'} <= sizes
    except (OSError, sp.SubprocessError):
        return False


def pipeline(camera, fps, target, preview, audio, hevc=False):
    height, _, mb, level, _ = MODES[fps]
    bitrate = mb * 1_000_000
    if hevc:
        bitrate, level = (16_000_000, '4.1') if fps == 60 else (7_200_000, '4.1' if fps == 120 else '5')
    codec = 'h265' if hevc else 'h264'
    width, padded = height * 16 // 9, (height + 31) & ~31
    # One VideoRecording stream. Only the dropping branch may lose frames.
    branch = ''
    if preview:
        small = preview.replace('width=512,height=288', 'width=256,height=144')
        branch = f'tee name=split ! {small} split. ! queue max-size-buffers=2 ! '
    # Signed 16-bit block offsets wrap after 32.768 ms with 1 µs ticks
    # when AAC leads a delayed encoder. 100 µs leaves 3.27 s of headroom.
    return f'''libcamerasrc camera-name="{camera}" !
        video/x-raw,format=NV12,width={width},height={padded},framerate={fps}/1 !
        identity eos-after={target + LEAD[fps] + 1} ! identity name=seq silent=false !
        {branch}v4l2{codec}enc output-io-mode=dmabuf-import capture-io-mode=mmap
        extra-controls="controls,video_bitrate={bitrate},video_peak_bitrate={bitrate},video_gop_size=30" !
        video/x-{codec},level=(string){level} ! {codec}parse ! queue ! mux.
        {audio if fps == 60 else ''}
        matroskamux name=mux timecodescale=100000 ! filesink location=capture.mkv'''


def worker(description, fd, seconds, limit, live):
    resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
    with socket.socket(fileno=fd) as peer:
        class Stop:
            def is_set(self):
                return bool(select.select([peer], [], [], 0)[0])

        def send(frame):
            try:
                peer.send(frame, socket.MSG_DONTWAIT)
            except BlockingIOError:
                pass

        started = gst_run.run(description, seconds + 10, stop=Stop(), allow_eos=True,
                              on_frame=send if live else None, frame_bytes=gyro_record.SIZE)
        return 2 if started is False else 0


STAMP = re.compile(rb'pts: (\d+):(\d+):([\d.]+),.*?offset: (\d+),')


def drive(child, view, fps, target, seconds, on_frame, stop):
    stamps = []
    lead = LEAD[fps]
    target += lead
    deadline = time.monotonic() + seconds + 24
    drain = None
    sent = lost = False
    tail = b''
    # Read identity messages as they arrive. Keep only the timestamps, never
    # buffer the whole debug log or queue RGB frames in the application.
    while True:
        now = time.monotonic()
        if now >= deadline:
            raise TimeoutError('High-speed camera did not stop')
        if not sent and (lost or (stop and stop.is_set()) or (drain and now >= drain)):
            try:
                view.send(b'S')
            except (BrokenPipeError, ConnectionResetError):
                pass
            sent = True
            deadline = min(deadline, now + 12)
        ready, _, _ = select.select([child.stderr, view], [], [], .04)
        if view in ready:
            try:
                frame = view.recv(gyro_record.SIZE + 1)
            except ConnectionResetError:
                frame = None
            if frame and on_frame and not sent:
                if len(frame) != gyro_record.SIZE:
                    raise ValueError('Short high-speed preview')
                on_frame(frame)
        if child.stderr in ready:
            data = os.read(child.stderr.fileno(), 65536)
            if not data:
                break
            *lines, tail = (tail + data).split(b'\n')
            if len(tail) > 65536:
                raise ValueError('Invalid camera diagnostics')
            for line in lines:
                if b'<seq> chain' not in line:
                    continue
                match = STAMP.search(line)
                if not match or len(stamps) >= target:
                    raise ValueError('Invalid camera timestamps')
                hh, mm, ss, seq = match.groups()
                if len(stamps) > lead and int(seq) != last + 1:
                    lost = True  # Drain with EOS before reporting the gap.
                last = int(seq)
                stamps.append(int(hh)*3600 + int(mm)*60 + float(ss))
                # Video ends at the exact count. Let Pulse and AAC catch up
                # before requesting EOS on the still-running microphone.
                if len(stamps) == target and fps == 60:
                    drain = time.monotonic() + .2
    rc = child.wait(timeout=3)
    if lost:
        raise ValueError('Camera lost pictures')
    cancelled = stop and stop.is_set()
    if rc == 2 or (cancelled and len(stamps) < lead + fps * .3):
        return False
    if rc:
        raise RuntimeError('High-speed capture failed. Check the camera, encoder and free space.')
    if len(stamps) != target and not cancelled:
        raise ValueError('Missing camera pictures')
    return stamps[lead:]


def capture(raw, desc, fps, seconds, on_frame, stop, front=False):
    if stop and stop.is_set():
        return False
    limit = (seconds + 5) * MODES[fps][-1] // 2
    desc = desc.replace('location=capture.mkv', f'location=/proc/self/fd/{raw.fileno()}')
    view, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with view, peer:
        env = dict(environment(fps, front), GST_DEBUG='identity:7', GST_DEBUG_NO_COLOR='1')
        env.pop('GST_DEBUG_FILE', None)
        with sp.Popen([sys.executable, '-B', __file__, desc, str(peer.fileno()), str(seconds),
                       str(limit), str(int(bool(on_frame)))], env=env, stdin=sp.DEVNULL,
                      stderr=sp.PIPE, start_new_session=True, pass_fds=(raw.fileno(), peer.fileno())) as proc:
            peer.close()
            try:
                return drive(proc, view, fps, seconds*fps, seconds, on_frame, stop)
            finally:
                if proc.poll() is None:
                    proc.kill()


def check_times(fps, pts, packets, stamps, finished):
    playback = MODES[fps][1]
    if len(pts) > fps * 60:
        raise ValueError('High-speed capture too long')
    if finished:
        for i, (t, p) in enumerate(zip(pts, packets)):
            if abs(t - i/playback) > .000001 or abs(float(p['duration_time']) - 1/playback) > .000001:
                raise ValueError('Incorrect playback timestamps')
        return
    if stamps is not None:
        if len(pts) != len(stamps):
            raise ValueError('Encoder lost pictures')
        if any(abs((t - pts[0]) - (s - stamps[0])) >= .001 for t, s in zip(pts, stamps)):
            raise ValueError('Encoder changed camera timestamps')
    for values in (pts, stamps) if stamps is not None else (pts,):
        if any(not 0 < b - a < 2/fps for a, b in zip(values, values[1:])):
            raise ValueError('Camera picture gap')
        if abs((len(values) - 1) / (values[-1] - values[0]) / fps - 1) > .01:
            raise ValueError('Unexpected camera rate')


if __name__ == '__main__':
    raise SystemExit(worker(sys.argv[1], *map(int, sys.argv[2:])))
