"""Known NV12 values through A52 Video's MP4 and live JPEG paths.

Default uses a synthetic software encoder. --venus needs an idle A52 encoder.
All inputs are generated, with no camera or microphone access.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'recording'))
import recorder

LEVELS = [0, 5, 10, 16, 24, 64, 128, 200, 235, 244, 250, 255]


def chart():
    line = b''.join(bytes([v]) * 160 for v in LEVELS)
    # A full-range Rec. 601 color patch above the gray bars.
    return (bytes([128]) * (1920 * 160) + line * 928
            + bytes([176, 176]) * (960 * 80) + bytes([128]) * (1920 * 464))


def samples(data, portrait=False):
    assert len(data) == 1920 * 1080 * 3

    def pixel(x, y):
        p = 3 * (x * 1080 + 1079 - y if portrait else y * 1920 + x)
        return tuple(data[p:p+3])

    patch = pixel(960, 80)
    print('Color patch', *patch)
    assert max(abs(x - y) for x, y in zip(patch, (195, 77, 213))) <= 6
    return [pixel(p, 540)[1] for p in range(80, 1920, 160)]


def decode(file, portrait=False):
    data = sp.check_output([
        'ffmpeg', '-nostdin', '-v', 'error', '-threads', '2', '-noautorotate',
        '-i', file, '-filter_threads', '2', '-frames:v', '1',
        '-pix_fmt', 'rgb24', '-threads', '1', '-f', 'rawvideo', '-'], timeout=12)
    return samples(data, portrait)


def gst_decode(venus):
    decoder = 'v4l2h264dec' if venus else 'avdec_h264'
    pipe = (f'filesrc location=clip.mp4 ! qtdemux ! h264parse ! {decoder} ! '
            'videoconvert ! video/x-raw,format=RGB ! multifilesink location=frame-%d max-files=1')
    sp.run(['gst-launch-1.0', '-q', *pipe.split()], check=True, timeout=16)
    last, = Path('.').glob('frame-*')
    assert last.name == 'frame-11'
    return samples(last.read_bytes())


def info(file):
    return json.loads(sp.check_output([
        'ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
        'stream=color_range,color_space,color_transfer,color_primaries,pix_fmt',
        '-of', 'json', file], timeout=8))['streams'][0]


def check(venus, playback_only):
    pattern = chart()
    outputs = []
    if not playback_only:
        photo = recorder.VideoPhotos(1080, 'main', Path('.'), lambda _: None)
        assert photo.request()
        photo.deliver(pattern)
        photo.finish()
        jpeg, = photo.saved
        still = decode(jpeg, portrait=True)
        print('JPEG gray', *still)
        outputs.append(still)
    if venus:
        pipeline = ('fdsrc fd=0 ! rawvideoparse format=nv12 width=1920 height=1088 framerate=30/1 ! '
                    'v4l2h264enc output-io-mode=mmap capture-io-mode=mmap '
                    'extra-controls=controls,video_bitrate=12000000,video_gop_size=30 ! '
                    'video/x-h264,level=(string)4 ! h264parse ! matroskamux ! filesink location=capture.mkv')
        cmd = ['gst-launch-1.0', '-q', *pipeline.split()]
    else:
        cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-f', 'rawvideo', '-pixel_format', 'nv12',
               '-video_size', '1920x1088', '-framerate', '30', '-i', 'pipe:0', '-c:v', 'libx264',
               '-threads', '2', '-preset', 'ultrafast', '-qp', '1', '-x264-params',
               'colorprim=bt709:transfer=bt709:colormatrix=bt709:fullrange=off', 'capture.mkv']
    sp.run(cmd, input=pattern * 12, timeout=16, check=True)
    print('Encoder', info('capture.mkv'))
    raw = sp.check_output(['ffmpeg', '-v', 'error', '-threads', '1', '-i', 'capture.mkv',
                           '-frames:v', '1', '-c:v', 'rawvideo', '-threads', '1', '-f', 'rawvideo', '-'])
    original = raw[1920*540+80:1920*541:160]
    print('Raw gray', *original)
    assert len(original) == len(LEVELS)
    assert max(abs(x - y) for x, y in zip(LEVELS, original)) <= 3
    recorder.finish(1080, 'night')
    video = decode('clip.mp4')
    meta = info('clip.mp4')
    print('MP4 flags', meta)
    mp4 = Path('clip.mp4').read_bytes()
    offset = mp4.find(b'colrnclx')
    print('Container', mp4[offset+8:offset+15].hex() if offset >= 0 else 'absent')
    print('MP4 gray', *video)
    print('Reference', *LEVELS)
    assert offset > 0 and mp4[offset+8:offset+15] == bytes.fromhex('0001000d000680')
    sp.run(['ffmpeg', '-v', 'error', '-i', 'clip.mp4', '-map', '0:v:0', '-c', 'copy',
            '-bsf:v', 'h264_mp4toannexb', 'stream.h264'], check=True, timeout=10)
    outputs.append(video)
    if venus or shutil.which('gst-launch-1.0'):
        outputs.append(gst_decode(venus))
        print('GStreamer gray', *outputs[-1])
    for result in outputs:
        assert max(abs(x - y) for x, y in zip(LEVELS, result)) <= 3
    for stream in (meta, info('stream.h264')):
        assert stream.get('color_range') == 'pc'
        assert stream.get('color_space') == 'smpte170m'
        assert stream.get('color_transfer') == 'iec61966-2-1'
        assert stream.get('color_primaries') == 'bt709'
    print('PASS known levels')


def check_4k():
    # Real-time branch with an AAC track, bottom padding and the same
    # misleading source tags. Double the chart with no level conversion.
    sp.run(['ffmpeg', '-v', 'error', '-f', 'rawvideo', '-pixel_format', 'nv12',
            '-video_size', '1920x1088', '-framerate', '30', '-i', 'pipe:0',
            '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo:d=1',
            '-filter_threads', '1', '-vf', 'scale=3840:2176:flags=neighbor',
            '-c:v', 'libx264', '-threads', '1', '-preset', 'ultrafast', '-qp', '1',
            '-x264-params', 'colorprim=bt709:transfer=bt709:colormatrix=bt709:fullrange=off',
            '-c:a', 'aac', 'capture.mkv'], input=chart()*18, check=True, timeout=30)
    recorder.finish(2160, None)
    data = sp.check_output([
        'ffmpeg', '-v', 'error', '-threads', '1', '-noautorotate', '-i', 'clip.mp4',
        '-filter_threads', '1', '-vf', 'scale=1920:1080:flags=neighbor', '-frames:v', '1',
        '-pix_fmt', 'rgb24', '-threads', '1', '-f', 'rawvideo', '-'], timeout=15)
    values = samples(data)
    assert max(abs(x - y) for x, y in zip(LEVELS, values)) <= 3
    print('PASS 4K with audio', *values)


if __name__ == '__main__':
    assert __debug__ and sys.argv[1:] in ([], ['--venus'], ['--venus', '--playback-only'])
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        check(bool(sys.argv[1:]), '--playback-only' in sys.argv)
        if len(sys.argv) == 1:
            Path('ordinary').mkdir()
            os.chdir('ordinary')
            check_4k()
