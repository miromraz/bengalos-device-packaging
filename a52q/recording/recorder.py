from contextlib import contextmanager
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import threading

import gst_run
import gyro_record
import hfr
import video_snap
from white_balance import camera_controls


# Camera indices change with probe order. These paths are stable on a52q.
CAMERAS = {
    'main': ('Main', 'cci@ac4a000/i2c-bus@0/camera@2d'),
    'front': ('Front', 'cci@ac4b000/i2c-bus@0/camera@1a'),
    'wide': ('Ultra-wide', 'cci@ac4a000/i2c-bus@1/camera@2d'),
    'macro': ('Macro', 'cci@ac4b000/i2c-bus@0/camera@3f'),
}

MAIN = '/base/soc@0/' + CAMERAS['main'][1]
AUDIO = '''pulsesrc ! audio/x-raw,format=S16LE,rate=48000,channels=2 ! queue name=microphone max-size-time=3000000000 !
        audioconvert ! voaacenc bitrate=256000 ! aacparse ! queue ! mux.'''

PREVIEW = '''queue leaky=downstream max-size-buffers=1 ! videorate drop-only=true !
    video/x-raw,framerate=12/1 ! videoconvertscale !
    video/x-raw,format=RGB,width=512,height=288,pixel-aspect-ratio=1/1 !
    videoflip video-direction=90r ! appsink name=view sync=false drop=true
    max-buffers=1 wait-on-eos=false'''


def configure():
    video_snap.configure()
    # The simple handler cannot negotiate the Venus NV12 stream. Enable PIX
    # before the first CameraManager starts, including when switching lenses.
    os.environ['LIBCAMERA_CAMSS_FRAME_DURATION'] = '1'
    os.environ['LIBCAMERA_CAMSS_CAMERAS'] = 'front,uw,macro'
    # Stock's exposure rules, tuning and stabiliser mode for a recording. Its
    # camera app gets a shorter shutter than other apps, 1/50 s in room light.
    os.environ['LIBCAMERA_CAMSS_USE'] = 'video'
    os.environ['A52Q_TUNING_VARIANT'] = 'samsung'
    os.environ['LIBCAMERA_CAMSS_TINTLESS'] = '1'
    # As on stock, faces count for metering and focus. Slow motion and the
    # stabilised recorders turn this off again, their time per picture is short.
    if Path('/run/a52q-3a/face.sock').is_socket():
        os.environ['LIBCAMERA_CAMSS_FACE_DETECT'] = '1'


def preview(camera):
    if camera == 'front':
        # The IMX616 faces the user and is mounted the opposite way around.
        # Mirror only the portrait viewfinder, never the saved picture.
        return PREVIEW.replace('video-direction=90r',
                               'video-direction=90l ! videoflip video-direction=horiz')
    return PREVIEW


# Visible width/height, Venus width/height, AVC and HEVC Mb/s and levels.
# "full" shares its height with FHD. Keep that key in recovery names too.
MODES = {
    1080: (1920, 1080, 1920, 1088, (17, '4'), (10, '4')),
    2160: (3840, 2160, 3840, 2176, (48, '5.1'), (28, '5.1')),
    720: (1280, 720, 1280, 736, (12, '3.2'), (7, '3.1')),
    1440: (1440, 1440, 1536, 1440, (17, '5'), (10, '4')),
    'full': (2400, 1080, 2432, 1088, (20, '5'), (12, '5')),
}


# The front sensor has 3264 columns. Only the private camera library with this file enlarges them to 4K.
FRONT_4K = Path('/var/lib/a52q-camera/ipe-video-front-samsung-video4k.tree')


def sizes(camera):
    if camera == 'macro':
        return (1080,)
    return tuple(key for key in MODES if key != 2160 or camera != 'front' or FRONT_4K.exists())


def view(camera, height, direct=False):
    if direct:      # the camera's own pictures, for camera_view.Direct
        return 'appsink name=view async=false sync=false enable-last-sample=false drop=true max-buffers=1 wait-on-eos=false'
    branch = preview(camera)
    if height in (1440, 'full', 720):
        w, h, stride, rows, *_ = MODES[height]
        cut = (stride-w)//2
        branch = branch.replace('videoconvertscale !',
                                f'videocrop left={cut} right={cut} bottom={rows-h} ! '
                                'videoconvertscale add-borders=true !')
    return branch


def source(height, point=None, *, camera='main', crop=''):
    if camera not in CAMERAS:
        raise ValueError('Unknown camera')
    if height not in sizes(camera) or (camera != 'main' and point is not None):
        raise ValueError('Unsupported size or manual white balance for this camera')
    path = '/base/soc@0/' + CAMERAS[camera][1]
    width, padded = MODES[height][2:4]
    return f'''libcamerasrc name={camera} {camera_controls(point)}{crop}camera-name="{path}" !
        video/x-raw,format=NV12,width={width},height={padded},framerate=30/1 !
        '''


class VideoPhotos:
    """One pending request or encoder job per recording. Never queue a burst."""
    def __init__(self, height, camera, folder, notify, mirror=False):
        self.height, self.mirror = height, mirror
        self.camera = camera
        self.visible, self.rows, self.width, self.padded = MODES[height][:4]
        self.size = self.width * self.padded * 3 // 2
        self.folder = folder
        self.notify = notify
        self.requested = threading.Event()
        self.lock = threading.Lock()
        self.closed = self.busy = False
        self.job = None
        self.saved = []
        self.failed = 0
        self.snap = None

    def request(self, zoom=1, look=None, turn=0):
        with self.lock:
            if self.closed or self.busy:
                return False
            self.zoom, self.look, self.turn = zoom, look, turn
            self.busy = True
            if self.snap:
                self.snap.request()
            self.requested.set()
            return True

    def _done(self, path):
        with self.lock:
            if path is None:
                self.failed += 1
            self.busy = False
        self.notify(path)

    def deliver(self, data):
        if (data is None or len(data) != self.size) and not (self.snap and self.snap.press):
            self._done(None)
            return
        self.job = threading.Thread(target=self._save, args=(data,))
        try:
            self.job.start()
        except RuntimeError:
            self.job = None
            self._done(None)

    def _save(self, data):
        from frames import save_jpeg
        path = None
        if self.snap:
            try:
                jpeg = self.snap.photo(self.zoom, self.look, self.turn, self.mirror)
                if jpeg:
                    name = datetime.now().strftime('A52-%Y%m%d-%H%M%S-%f')
                    path = save_jpeg(self.folder, name, jpeg)
                    self.saved.append(path)
            except (OSError, ValueError, ImportError, KeyError, subprocess.SubprocessError):
                pass
        if path or data is None or len(data) != self.size:
            self._done(path)
            return
        try:
            # Match the MP4's bottom crop and display matrix.
            turn = ('null', 'transpose=clock', 'hflip,vflip', 'transpose=cclock')[video_snap.right(self.camera, self.turn, self.mirror) // 90]
            result = subprocess.run([
                'ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-f', 'rawvideo',
                '-pixel_format', 'nv12', '-video_size', f'{self.width}x{self.padded}',
                '-color_range', 'pc', '-colorspace', 'smpte170m',
                '-i', 'pipe:0', '-filter_threads', '2',
                '-vf', f'crop={self.visible}:{self.rows}:{(self.width-self.visible)//2}:0,{"vflip," * self.mirror}{turn}',
                '-frames:v', '1', '-c:v', 'mjpeg', '-pix_fmt', 'yuvj420p',
                '-threads', '2', '-q:v', '2', '-f', 'image2pipe', 'pipe:1',
            ], input=data, capture_output=True, timeout=8, check=True)
            jpeg = result.stdout
            if jpeg.startswith(b'\xff\xd8') and jpeg.endswith(b'\xff\xd9'):
                name = datetime.now().strftime('A52-%Y%m%d-%H%M%S-%f')
                path = save_jpeg(self.folder, name, jpeg)
                self.saved.append(path)
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
        self._done(path)

    def close_requests(self):
        # Serialize with the GTK thread before the final appsink pull.
        with self.lock:
            self.closed = True

    def finish(self):
        self.close_requests()
        if self.job:
            self.job.join()
        if self.snap:
            self.snap.close()
        if self.requested.is_set():
            self.requested.clear()
            self._done(None)


# For the encoder, to save Front as the viewfinder shows it. As in Samsung's app the picture is turned over, not left to right:
# it lies on its side.
MIRROR = ',vertical_flip=1'


def pipeline(height, live=False, point=None, *, camera='main', photos=False, hevc=False, direct=None, mirror=False, silent=False):
    if height not in MODES or (hevc and camera == 'macro'):
        raise ValueError('Unsupported recording mode')
    mb, level = MODES[height][5 if hevc else 4]
    codec = 'h265' if hevc else 'h264'
    look = view(camera, height, bool(direct))
    branch = f'tee name=split ! {look} split. ! queue ! ' if live else ''
    if photos:
        if not live:
            raise ValueError('Photo capture needs a live recording')
        branch = (f'tee name=split ! {look} split. ! '
                  'appsink name=photo async=false sync=false enable-last-sample=false '
                  'max-buffers=1 drop=true wait-on-eos=false split. ! queue ! ')
    return source(height, point, camera=camera, crop=direct.crop if direct else '') + branch + f'''v4l2{codec}enc name=encoder output-io-mode=dmabuf-import capture-io-mode=mmap
        extra-controls="controls,video_bitrate={mb}000000,video_gop_size=30{MIRROR * mirror}" !
        video/x-{codec},level=(string){level} ! {codec}parse ! queue ! mux.
        {'' if silent else AUDIO}
        matroskamux name=mux ! filesink location=capture.mkv'''


def input_options(path):
    # A recovery file may have been replaced since the app last ran. Only
    # accept local Matroska, never a playlist or an external media source.
    return ['-f', 'matroska', '-protocol_whitelist', 'file'] if path.endswith('.mkv') else []


def probe(path, *, silent=False, fps=None, stamps=None):
    """silent: a Hyperlapse, whose pictures lie 1/30 s apart, or a number for every n-th picture of the camera with its own time."""
    fields = ('packet=stream_index,pts_time,dts_time,duration_time,flags:'
              'stream=index,codec_name,width,height,sample_rate,channels,has_b_frames,color_range,color_space,'
              'color_transfer,color_primaries:stream_side_data=rotation')
    data = json.loads(subprocess.check_output(
        ['ffprobe', '-v', 'error', '-show_entries', fields, '-of', 'json', *input_options(path), path]))
    if silent or fps in hfr.SLOW:
        video, = data['streams']
        if video['codec_name'] != 'h264' and not (fps in hfr.SLOW and video['codec_name'] == 'hevc'):
            raise ValueError('Unexpected silent video codec')
    else:
        video, audio = data['streams']
        if video['codec_name'] not in ('h264', 'hevc') or (audio['codec_name'], audio['sample_rate']) != ('aac', '48000'):
            raise ValueError('Expected AVC or HEVC and 48 kHz AAC')
    if fps:
        if video['has_b_frames'] or (fps == 60 and audio['channels'] != 2):
            raise ValueError('Unexpected high-speed format')
        height = hfr.MODES[fps][0]
        if path.endswith('.mkv') and (video['width'], video['height']) != (height*16//9, (height+31) & ~31):
            raise ValueError('Unexpected camera dimensions')
    if path.endswith('.mp4'):
        keys = ('color_range', 'color_space', 'color_transfer', 'color_primaries')
        if tuple(video.get(k) for k in keys) != ('pc', 'smpte170m', 'iec61966-2-1', 'bt709'):
            raise ValueError('Incorrect camera video colour metadata')
    tracks = []
    for stream in data['streams']:
        packets = [p for p in data['packets'] if p['stream_index'] == stream['index']]
        if fps and stream is video and path.endswith('.mkv'):
            packets = packets[hfr.LEAD[fps]:]
        pts = [float(p['pts_time']) for p in packets]
        if len(pts) < 2:
            raise ValueError('Missing media packets')
        if stream is video and 'K' not in packets[0]['flags']:
            raise ValueError('Missing initial keyframe')
        gaps = [b - a for a, b in zip(pts, pts[1:])]
        if min(gaps) <= 0:
            raise ValueError('Non-increasing presentation times')
        if fps and stream is video:
            hfr.check_times(fps, pts, packets, stamps, path.endswith('.mp4'))
        if (any(not abs(t - i / 30) <= .0011 for i, t in enumerate(pts)) if silent is True
                else silent and max(gaps) > (silent + 2) / 30):
            raise ValueError('Unexpected Hyperlapse timeline')
        if path.endswith('.mp4'):
            dts = [float(p['dts_time']) for p in packets]
            if any(a >= b for a, b in zip(dts, dts[1:])):
                raise ValueError('Non-increasing decode times')
        end = pts[-1] + float(packets[-1]['duration_time'])
        tracks.append((pts[0], end, len(pts), max(gaps), (len(pts)-1)/(pts[-1]-pts[0])))
    return video, *tracks


LAPSE_LABELS = {**{f'x{n}': f'{n}× Hyperlapse' for n in (4, 8, 16, 32, 64)}, 'auto': 'Auto Hyperlapse', 'night': 'Night Hyperlapse'}


def video_options(height, codec="h264", mirror=False):
    # Both direct PIX and the gyro path carry full-range Rec. 601 NV12.
    # Preserve the samples. Describe them in the codec VUI and MP4, with
    # the same sRGB approximation as Snapshot. Leaving the primaries
    # unspecified makes the A52 hardware decoder fall back to limited 709.
    w, h, stride, rows, *_ = MODES[height]
    side = (stride-w)//2
    crop = f'crop_left={side}:crop_right={side}:' if side else ''
    metadata = (f'{codec}_metadata={crop}crop_{"top" if mirror else "bottom"}={rows-h}:video_full_range_flag=1'
                ':matrix_coefficients=6:transfer_characteristics=13:colour_primaries=1')
    return ['-bsf:v', metadata, '-color_range:v', 'pc', '-colorspace:v', 'smpte170m',
            '-color_trc:v', 'iec61966-2-1', '-color_primaries:v', 'bt709',
            '-movflags', '+faststart', *video_snap.location()] + (['-tag:v', 'hvc1'] if codec == 'hevc' else [])


def rotation(camera, turn, mirror=False):
    """The same as an MP4 has it: to the left, and to the right with a minus"""
    right = video_snap.right(camera, turn, mirror)
    return 90 if right == 270 else -right


def lies(stream, wanted):
    """Whether a clip has this rotation. Without one it has none."""
    shown = next((d['rotation'] for d in stream.get('side_data_list', []) if 'rotation' in d), 0)
    return (shown - wanted) % 360 == 0


def finish_hyperlapse(src, dest, mode, camera='main', turn=0, mirror=False):
    # The chosen pictures play at 30 fps, as the gyro recorder of the main camera has timed them already. There is no
    # microphone interval to trim. Preserve the first keyframe and the tail.
    _, original = probe(src, silent=camera == 'main' or int(mode[1:]))
    turned = rotation(camera, turn, mirror)
    options = video_options(1080, mirror=mirror)
    options[1] += ',setts=pts=round(N/(30*TB)):dts=round(N/(30*TB)):duration=round(1/(30*TB))'
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-display_rotation:v:0', str(turned),
                    *input_options(src), '-i', src, '-map', '0:v:0', '-c', 'copy',
                    *options, dest], check=True)
    stream, video = probe(dest, silent=True)
    if ((stream['width'], stream['height']) != (1920, 1080) or video[2] != original[2]
            or abs(video[1] - video[2] / 30) > .003
            or not lies(stream, turned)):
        raise ValueError('Unexpected Hyperlapse format or length')
    speed = mode[1:] + 'x' if mode[0] == 'x' else mode.title()
    print(f'Hyperlapse {speed}, {video[2]} frames, {video[1]:.3f}s silent')


def finish_hfr(src, dest, fps, live, camera='main', turn=0, mirror=False):
    height, playback, *_ = hfr.MODES[fps]
    source_stream, video, *sound = probe(src, fps=fps)
    count = video[2]
    duration = count / playback
    options = video_options(height, source_stream['codec_name'], mirror)
    at = f'round(N/({playback}*TB))'
    if fps in hfr.SLOW:
        # AVC counts fields, HEVC counts progressive pictures.
        ticks = 30 if source_stream['codec_name'] == 'hevc' else 60
        options[1] = f'noise=drop=lt(n\\,{hfr.LEAD[fps]}),{options[1]}:tick_rate={ticks}'
    # Count in input ticks. setts time_base is ignored by some FFmpeg builds.
    # 9000 Hz is divisible by 30 and 60. Rounding through 100 µs input
    # ticks still gives the exact output tick for every packet.
    options[1] += f',setts=pts={at}:dts={at}:duration=round(1/({playback}*TB))'
    turned = rotation(camera, turn, mirror)
    rotate = ['-display_rotation:v:0', str(turned)] if live else []
    mux = ['-c', 'copy']
    if sound:
        audio, = sound
        span = video[1] - video[0]
        whole = audio[0] <= video[0] + .025 and audio[1] >= video[1] - .050 and audio[3] <= .025
        # Silence where sound is missing: the clip cannot be taken again.
        fill = '' if whole else f'aresample=async=1:min_hard_comp=.02:first_pts=0,apad=whole_dur={span},'
        if whole and abs(span - duration) < .010:
            mux += ['-ss', str(video[0]), '-t', str(duration)]
        else:
            # At 60.06 fps the microphone would drift by 60 ms in a minute.
            # Fit its original interval to the exact picture timeline. Output
            # -t here would discard the last pictures from a slower sensor.
            rate = round(48000 * span / duration)
            mux = ['-c:v', 'copy', '-c:a', 'aac', '-b:a', '128k', '-af',
                   f'atrim=start={video[0]}:end={video[1]},asetpts=PTS-{f"{video[0]}/TB" if fill else "STARTPTS"},{fill}'
                   f'asetrate={rate},aresample=48000']
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-copyts', *rotate,
                    *input_options(src), '-i', src, *mux, *options,
                    '-video_track_timescale', '9000', dest], check=True)
    stream, final, *sound = probe(dest, fps=fps)
    if ((stream['width'], stream['height']) != (height * 16 // 9, height)
            or final[2] != count or abs(final[1] - duration) > .000002
            or (live and not lies(stream, turned))):
        raise ValueError('Unexpected high-speed clip size or duration')
    if sound:
        start, end, _, gap, _ = sound[0]
        if (abs(start) > .025 or abs(end - duration) > .050 or gap > .025
                or abs(end - start - duration) > .050):
            raise ValueError('Microphone and video out of sync')
        print(f'Stereo AAC {start:.3f}–{end:.3f}s, largest step {gap*1000:.2f} ms')
    print(f'{count} pictures at {video[4]:.2f} fps, largest step {video[3]*1000:.2f} ms, '
          f'played at {playback} fps for {duration:.3f}s')


def finish(height, seconds, directory=Path('.'), *, camera='main', capture=None, turn=0, mirror=False):
    # The microphone starts before the sensor. Keep only the common interval,
    # preserving packet times and cropping the Venus alignment padding in the SPS.
    src, dest = str(capture or directory / 'capture.mkv'), str(directory / 'clip.mp4')
    if isinstance(seconds, str) and seconds.startswith('hfr'):
        fps = int(seconds[3:].rstrip('p'))
        if fps not in hfr.RATES.get(camera, ()) or height != hfr.MODES[fps][0]:
            raise ValueError('Invalid high-speed recording')
        return finish_hfr(src, dest, fps, seconds.endswith('p'), camera, turn, mirror=mirror)
    if seconds in LAPSE_LABELS:
        if height != 1080 or (camera != 'main' and seconds[0] != 'x'):
            raise ValueError('Invalid Hyperlapse capture')
        return finish_hyperlapse(src, dest, seconds, camera, turn, mirror)
    original, v, a = probe(src)
    if height not in sizes(camera) or (original['width'], original['height']) != MODES[height][2:4]:
        raise ValueError('Unexpected camera dimensions')
    rotate = []
    # Stop ends both tracks within a few packets: cut to the shorter one. Sound that was lost earlier must not cost pictures.
    overlap = (a[1] if v[1] - .5 < a[1] < v[1] else v[1]) - v[0]
    if round(overlap * 1e6) < 300_000:
        raise ValueError('Insufficient camera data')
    if seconds is None:
        # Keep the measured interval. Adding the start back to this float can
        # put a valid capture just beyond its own end (1.009 to 5.015 s).
        seconds = overlap
        rotate = ['-display_rotation:v:0', str(rotation(camera, turn, mirror))]
    elif v[1] - v[0] + 0.000001 < seconds:
        raise ValueError('Insufficient camera data')
    # probe() reports absolute packet PTS. Keep that time base through the
    # output seek, even if the microphone's first packet arrived after zero.
    # Rebasing the input first would seek past the initial video keyframe.
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-copyts', *rotate, *input_options(src), '-i', src,
                    '-ss', str(v[0]), '-t', str(seconds), '-c', 'copy',
                    *video_options(height, original['codec_name'], mirror), dest], check=True)
    stream, video, audio = probe(dest)
    print(f'Camera startup {v[0]:.3f}s. {video[2]} frames at {video[4]:.2f} fps, '
          f'{audio[2]} AAC packets. Video {video[0]:.3f}–{video[1]:.3f}s, '
          f'audio {audio[0]:.3f}–{audio[1]:.3f}s. '
          f'Largest steps {video[3]*1000:.1f}/{audio[3]*1000:.1f} ms.')
    if (stream['width'], stream['height']) != MODES[height][:2] or stream['codec_name'] != original['codec_name']:
        raise ValueError('Unexpected output size')
    check_track_times(video, audio, seconds)


def check_track_times(video, audio, seconds):
    # ffprobe reports six decimals. A 50 ms difference such as 2.00 - 1.95
    # rounds above the limit in binary floating point.
    # Late or missing sound is printed above, not refused: the clip cannot be taken again.
    end = round(seconds * 1_000_000)
    v, a = [[round(t * 1_000_000) for t in track[:2]] for track in (video, audio)]
    if abs(v[0]) > 25_000 or abs(v[1] - end) > 50_000 or a[0] < -25_000 or a[1] - end > 50_000:
        raise ValueError(f'Track timing outside limits, video {v}, audio {a}, target {end} us')


# A private file survives a failed pipeline, mux, publication or app exit.
# Keep the trim and rotation settings with it, even when no more bytes can
# be written. No sidecar or global database is required for a retry.
RECOVERY = re.compile(r'\.a52-(main|front|wide|macro)-(720|1080|1440|2160|full)-(hfr60p?|hfr120p?|hfr240p?|x4|x8|x16|x32|x64|auto|night|live|[1-9]|[1-5][0-9]|60)-(?:t(90|180|270)-)?(mirror-)?[a-z0-9_]+\.mkv')


class InterruptedCapture(RuntimeError):
    """The original capture remains available after an unsuccessful save."""


def check_output(output):
    output = output.absolute()
    if output.suffix.lower() != '.mp4' or os.path.lexists(output):
        raise ValueError('Choose an unused .mp4 filename')
    return output


def private_capture(path):
    info = path.lstat()
    return (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
            and info.st_mode & 0o077 == 0 and info.st_nlink == 1 and info.st_size > 0)


def pending(folder):
    clips = []
    for path in folder.glob('.a52-*.mkv'):
        match = RECOVERY.fullmatch(path.name)
        try:
            if match and private_capture(path):
                label = LAPSE_LABELS.get(match[3], CAMERAS[match[1]][0])
                clips.append((path.stat().st_mtime, path, label))
        except OSError:
            continue
    return sorted(clips, reverse=True)


def publish(raw, output, height, seconds, camera, capture=None, turn=0, mirror=False):
    capture = capture or Path(raw.name)
    os.fsync(raw.fileno())
    # Only the derived MP4 is disposable. Keep the source until the final
    # name and its data have both reached the filesystem.
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        directory = Path(tmp)
        finish(height, seconds, directory, camera=camera, capture=capture, turn=turn, mirror=mirror)
        clip = directory / 'clip.mp4'
        clip.chmod(0o600)
        with clip.open('rb') as saved:
            os.fsync(saved.fileno())
        os.link(clip, output)
        parent = os.open(output.parent, os.O_DIRECTORY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    if os.path.samestat(os.fstat(raw.fileno()), capture.lstat()):
        capture.unlink()


@contextmanager
def locked_capture(capture):
    capture = capture.absolute()
    match = RECOVERY.fullmatch(capture.name)
    if not match or not private_capture(capture):
        raise ValueError('Choose a private A52 recovery file')
    with open(capture, 'rb', opener=lambda path, flags: os.open(path, flags | os.O_NOFOLLOW)) as raw:
        fcntl.flock(raw, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not os.path.samestat(os.fstat(raw.fileno()), capture.lstat()):
            raise ValueError('Capture changed')
        yield raw, match.groups()


def discard(capture, expected):
    with locked_capture(capture) as (raw, _):
        current = os.fstat(raw.fileno())
        if not os.path.samestat(current, expected) or current.st_ctime_ns != expected.st_ctime_ns:
            raise ValueError('Capture changed')
        capture.unlink()


def recover(capture, output):
    output = check_output(output)
    with locked_capture(capture) as (raw, (camera, height, length, turn, mirror)):
        if length == 'live':
            length = None
        elif length not in LAPSE_LABELS and not length.startswith('hfr'):
            length = int(length)
        publish(raw, output, height if height == 'full' else int(height), length, camera, turn=int(turn or 0), mirror=bool(mirror))


def record(output, height, seconds=None, *, on_frame=None, stop=None, point=None, camera='main', stabilize=False, hyperlapse=False, shots=None, fps=None, hevc=False, turn=0, mirror=False):
    """Without a length it goes on until 'stop', or until the storage is nearly full. 'turn': of the phone, to the right. mirror: Front as in the viewfinder.
    hyperlapse: a key of LAPSE_LABELS. Only the main camera's is stabilised."""
    output = check_output(output)
    if not (stop if seconds is None else 1 <= seconds <= 60):
        raise ValueError('Choose 1 to 60 seconds')
    if hevc and (stabilize or hyperlapse or camera == 'macro'):
        raise ValueError('HEVC unavailable for this mode')
    if fps is not None:
        if (fps not in hfr.MODES or height != hfr.MODES[fps][0]
                or fps not in hfr.RATES.get(camera, ())
                or point is not None or shots or stabilize or hyperlapse):
            raise ValueError('Unsupported high-speed camera or settings')
        sensor = '/base/soc@0/' + CAMERAS[camera][1]
        if not hfr.available(fps, sensor):
            raise ValueError('High-speed camera mode unavailable')
    if hyperlapse:
        if (hyperlapse not in LAPSE_LABELS or height != 1080 or camera == 'macro' or shots
                or (camera != 'main' and hyperlapse[0] != 'x')):
            raise ValueError('Invalid Hyperlapse speed or settings')
        if hyperlapse == 'night' and not gyro_record.night_available():
            raise ValueError('Night Hyperlapse recorder is not installed')
        if hyperlapse == 'auto' and not gyro_record.auto_available():
            raise ValueError('Automatic Hyperlapse recorder is not installed')
        if camera == 'main' and not (gyro_record.hyperlapse_available() if hyperlapse in ('x4', 'auto', 'night')
                                     else gyro_record.speeds_available()):
            raise ValueError('Hyperlapse recorder is not installed')
        stabilize = camera == 'main'
    if shots and (stabilize or (height, camera) != (shots.height, shots.camera)):
        raise ValueError('Photo mode does not match the video')
    if stabilize:
        if camera not in ('main', 'wide') or height != 1080 or point is not None:
            raise ValueError('Gyro video needs the main camera, or the ultra-wide one for Super Steady, '
                             'at 1080p with auto white balance')
        if not gyro_record.available(camera):
            raise ValueError('Gyro recorder is not installed')
    if stop is not None and stop.is_set():
        return False
    budget = 16_000_000 if height == 2160 else 6_000_000 if height == 'full' else 5_000_000
    if fps:
        budget = hfr.MODES[fps][-1]
    fits = (shutil.disk_usage(output.parent).free - 32_000_000) // budget - 5
    if fits < (seconds or 10):
        raise OSError('Insufficient space for capture and remux')
    if seconds is None:
        seconds = min(fits, gyro_record.longest(camera)) if stabilize else fits
    if fps:
        desc = hfr.pipeline(sensor, fps, seconds * fps, preview(camera) if on_frame else None, AUDIO,
                            hevc, MIRROR * mirror)
    else:
        configure()
    if not stabilize and not fps:
        desc = pipeline(height, live=bool(on_frame), point=point, camera=camera, photos=bool(shots), hevc=hevc,
                        direct=on_frame if hasattr(on_frame, 'attach') else None, mirror=mirror, silent=bool(hyperlapse))
    length = 'live' if on_frame else seconds
    if hyperlapse:
        length = hyperlapse
    if fps:
        length = f'hfr{fps}' + ('p' if on_frame else '')
    prefix = f'.a52-{camera}-{height}-{length}-' + f't{turn}-' * bool(turn) + 'mirror-' * mirror
    # A failed HFR session must not be recoverable as a verified movie.
    verified = not fps
    with tempfile.NamedTemporaryFile(dir=output.parent, prefix='.checking-' if fps else prefix, suffix='.mkv',
                                     delete=False) as raw:
        capture = Path(raw.name)
        fcntl.flock(raw, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            if fps:
                started = hfr.capture(raw, desc, fps, seconds, on_frame, stop, camera == 'front')
                if started:
                    probe(str(capture), fps=fps, stamps=started)
                    checked = capture.with_name(prefix + capture.name.removeprefix('.checking-'))
                    os.link(capture, checked)
                    capture.unlink()
                    capture = checked
                    verified = True
            elif stabilize:
                started = gyro_record.capture(raw, seconds, on_frame, stop, hyperlapse, camera)
            else:
                # Keep user paths out of the pipeline, including spaces or quotes.
                target = desc.replace('location=capture.mkv', f'location=/proc/self/fd/{raw.fileno()}')
                # Samsung's 3472-square rear photo exceeds our 3468-row raw.
                if shots and video_snap._library and (camera == 'front' or
                                                       (camera == 'main' and height != 1440)):
                    try:
                        shots.snap = video_snap.Channel(camera, height)
                        shots.snap.enable()
                    except OSError:
                        shots.snap = None
                started = gst_run.run(target, seconds + 5 * (not hyperlapse), on_frame=on_frame, stop=stop, shots=shots,
                                      every=int(hyperlapse[1:]) if hyperlapse else 1)
            if started is False:
                if os.path.samestat(os.fstat(raw.fileno()), capture.lstat()):
                    capture.unlink()
                return False
            publish(raw, output, height, None if length == 'live' else length, camera, capture, turn, mirror)
        except Exception as exc:
            if not verified or not os.fstat(raw.fileno()).st_size:
                capture.unlink(missing_ok=True)
                raise
            raise InterruptedCapture(f'Original kept at {capture}. {exc}') from exc
