"""Use synthetic GStreamer frames unless explicitly testing installed hardware."""
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import time
import traceback
from unittest.mock import patch

night = sys.argv[1:] == ['--installed-night']
hdr = sys.argv[1:] == ['--installed-hdr']
binned = night or hdr
device = binned or sys.argv[1:] == ['--installed']
if not __debug__ or not (device or len(sys.argv) == 1):
    raise SystemExit('Run without optimization and with no arguments, --installed, --installed-hdr or --installed-night')
if device:
    assert Path('/proc/device-tree/model').read_bytes() == b'Samsung Galaxy A52\0'
    tmp = Path(os.environ['TMPDIR']).resolve()
    assert tmp.is_relative_to(Path('/run/user') / str(os.getuid()))
    assert tmp.stat().st_mode & 0o777 == 0o700
    assert subprocess.check_output(['findmnt', '-rn', '-o', 'FSTYPE', '-T', tmp]).strip() == b'tmpfs'

base = Path.home() / '.local/lib/a52-photo-ui'
sys.path.insert(0, str(base))
if device:
    import a52_photo as photo
else:
    # Simulate the installed December service marker only.
    real_is_file = Path.is_file
    with patch.object(Path, 'is_file', lambda p: p.name == '50-a52q-hdr.conf' or real_is_file(p)):
        import a52_photo as photo

real_view = photo.viewfinder
real_save = photo.save
real_run = photo.gst_run.run
running = False
seen, saved, steps = [], [], []
# Picker index, lens and helper mode. Hardware runs take just the requested shot.
shots = [(1, 'front', None), (0, 'main', None), (2, 'main', 'photo'), (3, 'main', 'night'), (4, 'main', 'hdr')]
if device:
    shots = shots[-1:] if hdr else shots[3:4] if night else shots[:1]
app = photo.Photo()
started = time.monotonic()


def preview(lens):
    seen.append(lens)
    pipe = real_view(lens)
    assert 'pulsesrc' not in pipe
    assert ('video-direction=horiz' in pipe) == (lens == 'front')
    if device:
        return pipe
    return 'videotestsrc is-live=true ! ' + pipe.split('!', 1)[1]


def pipeline(*args, **kwargs):
    global running
    assert not running
    running = True
    try:
        return real_run(*args, **kwargs)
    finally:
        running = False


def verify_jpeg(output, report):
    assert output.parent == folder
    assert output.stat().st_mode & 0o777 == 0o600
    info = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-threads', '1', '-show_entries',
        'frame_tags=ExposureTime,ExifIFD/ExposureTime:stream=codec_name,width,height',
        '-of', 'json', output], stderr=subprocess.PIPE, timeout=12))
    stream, = info['streams']
    frame, = info['frames']
    assert stream['codec_name'] == 'mjpeg'
    dims = (stream['width'], stream['height'])
    assert dims == ((4624, 3468) if binned else (6528, 4896))
    # FFmpeg 8.1 consumes Orientation to make a display matrix and prefixes
    # ExposureTime with the IFD name. Read the original orientation directly.
    with output.open('rb') as image:
        assert image.read(12) == b'\xff\xd8\xff\xe1\x00HExif\0\0'
        tiff = image.read(64)
    assert struct.unpack_from('<2sHIH', tiff) == (b'II', 42, 8, 2)
    assert struct.unpack_from('<HHII', tiff, 10) == (274, 3, 1, 6 if binned else 8)
    tags = frame['tags']
    stamp = tags.get('ExifIFD/ExposureTime') or tags['ExposureTime']
    numerator, denominator = map(int, stamp.split(':'))
    assert 0 < numerator <= 10 * denominator
    exposure = round(numerator * 1_000_000 / denominator)
    stats = []
    if binned:
        name = 'hdr' if hdr else 'night'
        match = re.match(rf'Saved main {name} 4624 × 3468 JPEG \((6|12) frames, (\d+) µs\) to ', report)
        assert match and int(match[2]) == exposure and (not hdr or match[1] == "6")
        # Sample the decoded JPEG luma plane in memory, before display rotation.
        gray = subprocess.check_output([
            'ffmpeg', '-v', 'error', '-nostdin', '-threads', '1', '-filter_threads', '1',
            '-noautorotate', '-i', output, '-frames:v', '1', '-vf', 'extractplanes=y',
            '-threads', '1', '-pix_fmt', 'gray', '-f', 'rawvideo', '-'],
            stderr=subprocess.PIPE, timeout=15)
        assert len(gray) == dims[0] * dims[1]
        sample = sorted(gray[::37])
        stats = [f'frames={match[1]}', f'gray_median={sample[len(sample) // 2]}',
                 f'gray_p99={sample[len(sample) * 99 // 100]}']
    print('HDR' if hdr else 'Night' if night else 'Front', 'JPEG', f'{dims[0]},{dims[1]}',
          'mode 0600', f'exposure_us={exposure}', *stats)


def capture(lens, mode):
    assert not running and app.stop.is_set()
    assert (lens, mode) == shots[len(saved)][1:]
    if device:
        run = subprocess.run
        reports = []

        def helper(args, **kwargs):
            kwargs.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding='utf-8')
            result = run(args, **kwargs)
            reports.append(result.stdout)
            return result

        try:
            with patch.object(photo.subprocess, 'run', helper):
                output = real_save(lens, mode)
            report, = reports
            verify_jpeg(output, report)
        except Exception as error:
            # CalledProcessError contains the private destination path.
            raise RuntimeError(f'JPEG check failed ({type(error).__name__})') from None
    else:
        with patch.object(photo.subprocess, 'run') as command:
            output = real_save(lens, mode)
            args = [photo.COMMAND, '--camera', lens]
            if mode:
                args.extend(['--mode', mode])
            command.assert_called_once_with([*args, output], check=True, stdout=subprocess.DEVNULL)
    saved.append((lens, mode))
    return output


def drive():
    try:
        if time.monotonic() - started > (105 if device else 22):
            raise TimeoutError(steps)
        if not app.window or not app.window.get_mapped():
            return True
        if not steps:
            # No input seat on a dedicated headless compositor. Simulate only
            # activation, never the shutter, camera or pipeline on the A52.
            if not app.window.is_active():
                if device:
                    assert os.environ.get('WLR_BACKENDS') == 'headless'
                print('Simulating focus on mapped window')
                app.window.is_active = lambda: True
            assert not seen and not saved
            if binned:
                app.lens.set_selected(shots[0][0])
            app.shutter.emit('clicked')
            assert not app.shutter.get_sensitive()
            steps.append('open')
        elif app.mode == 'preview' and app.fresh():
            frame = app.preview.get_paintable()
            assert (frame.get_intrinsic_width(), frame.get_intrinsic_height()) == (360, 480)
            assert app.shutter.get_sensitive()
            index, lens, mode = shots[len(saved)]
            if app.lens.get_selected() != index:
                app.lens.set_selected(index)
                steps.append('switch')
            else:
                assert seen[-1] == app.camera == lens and app.capture_mode == mode
                app.shutter.emit('clicked')
                app.shutter.emit('clicked')
                assert not app.shutter.get_sensitive()
                if not device and 'cancel' not in steps:
                    app.hidden()
                    steps.append('cancel')
                else:
                    steps.append('save')
        elif app.mode == 'idle':
            if steps[-1] == 'cancel':
                assert not saved and app.preview.get_paintable() is None
                app.shutter.emit('clicked')
                steps.append('retry')
            else:
                assert steps[-1] == 'save' and len(saved) == steps.count('save')
                assert app.status.get_text().startswith('Saved in ')
                assert app.shutter.get_sensitive() and app.lens.get_sensitive()
                assert app.preview.get_paintable() is None
                if len(saved) < len(shots):
                    app.shutter.emit('clicked')
                    steps.append('open')
                    return True
                steps.append('done')
                app.window.close()
                return False
    except Exception:
        traceback.print_exc()
        app.quit()
        return False
    return True


with tempfile.TemporaryDirectory(dir=tmp if device else None) as work:
    folder = Path(work)
    photo.pictures = lambda: folder
    photo.viewfinder = preview
    photo.save = capture
    photo.gst_run.run = pipeline
    photo.GLib.timeout_add(70, drive)
    assert app.run([]) == 0
    assert steps[-1:] == ['done'], steps
    if device:
        assert seen == (['main'] if binned else ['main', 'front'])
    else:
        assert seen == ['main', 'front', 'front', 'front', 'main', 'main', 'main', 'main']
    print('PASS', steps, seen, saved)
