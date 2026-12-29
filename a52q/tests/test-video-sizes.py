"""Simulate sensor and Venus output. Run the recorder's real remux, checks and recovery."""
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'recording'))
import recorder as r


def encoded(path, key, hevc, rate):
    w, h = r.MODES[key][2:4]
    # Two equal-length real tracks. The remux keeps the first second.
    encoder = (['libx265', '-x265-params', 'log-level=error:bframes=0:pools=2:frame-threads=2']
               if hevc else ['libx264', '-bf', '0'])
    sp.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i',
            f'color=gray:size={w}x{h}:rate={rate}:duration=1.2', '-f', 'lavfi', '-i',
            'anullsrc=r=48000:cl=stereo:d=1.2', '-c:v', *encoder, '-preset', 'ultrafast',
            '-threads', '2', '-c:a', 'aac', str(path)], check=True)


def check(path, key, codec, rate, count):
    data = json.loads(sp.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v',
                      '-show_entries', 'stream=codec_name,width,height:packet=pts_time', '-of', 'json', path]))
    stream, = data['streams']
    assert (stream['width'], stream['height']) == r.MODES[key][:2] and stream['codec_name'] == codec
    pts = [float(p['pts_time']) for p in data['packets']]
    assert len(pts) == count and all(abs(t-i/rate) <= .0011 for i, t in enumerate(pts)), pts
    rows = sp.check_output(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-threads', '3',
                            '-i', path, '-map', '0:v', '-fps_mode', 'passthrough',
                            '-enc_time_base:v', 'demux', '-f', 'framecrc', '-'])
    assert len([line for line in rows.splitlines() if not line.startswith(b'#')]) == count
    assert path.stat().st_mode & 0o777 == 0o600
    print('PASS', key, codec, count, 'pictures and PTS')


with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    out = folder / 'clip.mp4'
    for camera in r.CAMERAS:
        for key in r.MODES:
            if key not in r.sizes(camera):
                try:
                    r.pipeline(key, camera=camera)
                except ValueError:
                    continue
                raise AssertionError((camera, key))
            for hevc in (False, True) if camera != 'macro' else (False,):
                desc = r.pipeline(key, camera=camera, live=True, photos=True, hevc=hevc)
                _, _, w, h, avc, he = r.MODES[key]
                assert f'width={w},height={h},framerate=30/1' in desc
                assert f'video_bitrate={(he if hevc else avc)[0]}000000,' in desc
                assert ('v4l2h265enc' if hevc else 'v4l2h264enc') in desc
    for key in r.MODES:
        for hevc in (False, True):
            camera = 'wide' if key == 2160 else 'front'
            codec = 'hevc' if hevc else 'h264'

            def capture(desc, *args, **kwargs):
                fd = int(re.search(r'/proc/self/fd/(\d+)', desc)[1])
                encoded(Path(os.readlink(f'/proc/self/fd/{fd}')), key, hevc, 30)
                return True

            with patch.object(r.gst_run, 'run', capture):
                if key == 'full':
                    with patch.object(r, 'finish', side_effect=ValueError('interrupted')):
                        try:
                            r.record(out, key, 1, camera=camera, hevc=hevc)
                        except r.InterruptedCapture:
                            pass
                    (_, rescue, _), = r.pending(folder)
                    r.recover(rescue, out)
                else:
                    r.record(out, key, 1, camera=camera, hevc=hevc)
            check(out, key, codec, 30, 30)
            out.unlink()

    # Keep the actual HFR worker, identity trace and stereo mux for Front.
    hardware = r.hfr.pipeline

    def simulated(*args):
        desc = hardware(*args)
        assert '/camera@1a' in desc and 'video-direction=90l' in desc
        desc = re.sub(r'libcamerasrc .*? !', 'videotestsrc is-live=true pattern=black !', desc)
        desc = desc.replace('pulsesrc', 'audiotestsrc is-live=true wave=silence')
        desc = desc.replace('voaacenc', 'avenc_aac').replace('h264parse ! ', '')
        return re.sub(r'v4l2h264enc.*?video/x-h264,level=\(string\)[0-9.]+',
                      'x264enc tune=zerolatency speed-preset=ultrafast threads=4 key-int-max=30',
                      desc, flags=re.S)

    frames = []
    with patch.object(r.hfr, 'available', return_value=True), patch.object(r.hfr, 'pipeline', simulated):
        r.record(out, 1080, 2, camera='front', fps=60, on_frame=frames.append)
    assert frames and len(frames[0]) == 144*256*3
    check(out, 1080, 'h264', 60, 120)
    out.unlink()
    frames.clear()
    with patch.object(r.hfr, 'available', return_value=True), patch.object(r.hfr, 'pipeline', simulated):
        r.record(out, 720, 2, camera='front', fps=120, on_frame=frames.append)
    assert frames and len(frames[0]) == 144*256*3
    check(out, 720, 'h264', 30, 240)
    assert r.RECOVERY.fullmatch('.a52-front-720-hfr120p-test.mkv')
    out.unlink()
    # This host has libx265 in FFmpeg but no GStreamer HEVC encoder.
    # Exercise both real high-speed remux paths, including the 90-frame cut.
    for fps, key, bitrate in [(60, 1080, 16_000_000), (120, 720, 7_200_000), (240, 720, 7_200_000)]:
        camera = 'front' if fps == 120 else 'main'
        desc = hardware('/base/soc@0/' + r.CAMERAS[camera][1], fps, fps, None, r.AUDIO, True)
        assert 'v4l2h265enc' in desc and f'video_bitrate={bitrate},' in desc
        path = folder / 'capture.mkv'
        if fps == 60:
            encoded(path, key, True, fps)
        else:
            sp.run(['ffmpeg', '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
                    f'color=gray:size=1280x736:rate={fps}', '-frames:v', str(fps + 90), '-c:v', 'libx265',
                    '-preset', 'ultrafast', '-x265-params',
                    'log-level=error:bframes=0:pools=2:frame-threads=2:keyint=30:open-gop=0',
                    path], check=True)
        # Match the recorder's 100 us ticks instead of FFmpeg's 1 ms ticks.
        muxed = folder / 'timed.mkv'
        sound = 'demux.audio_0 ! queue ! mux.audio_0' if fps == 60 else ''
        r.gst_run.run(f'filesrc location="{path}" ! matroskademux name=demux '
                      f'demux.video_0 ! queue ! mux.video_0 {sound} '
                      f'matroskamux name=mux timecodescale=100000 ! filesink location="{muxed}"',
                      5, allow_eos=True)
        r.finish_hfr(str(muxed), str(out), fps, True, camera)
        check(out, key, 'hevc', 60 if fps == 60 else 30, 72 if fps == 60 else fps)
        path.unlink()
        muxed.unlink()
        out.unlink()
    assert r.hfr.environment(60, True)['LIBCAMERA_CAMSS_CAMERAS'] == 'front'
    assert 'LIBCAMERA_CAMSS_CAMERAS' not in r.hfr.environment(60)
    with patch.object(r.hfr, 'available', return_value=True):
        for camera, fps, key in [('main', 120, 720), ('wide', 120, 720), ('front', 240, 720), ('wide', 60, 1080), ('macro', 60, 1080)]:
            try:
                r.record(out, key, 1, camera=camera, fps=fps)
            except ValueError:
                continue
            raise AssertionError('unsupported HFR')
