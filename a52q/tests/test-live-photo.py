"""Private synthetic NV12 and GStreamer checks for the recording shutter."""
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import threading
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'recording'))
import recorder
import gst_run
from frames import save_jpeg


def decode(photo):
    return sp.check_output(['ffmpeg', '-v', 'error', '-xerror', '-i', photo, '-f', 'rawvideo',
                            '-threads', '1', '-pix_fmt', 'gray', '-'])


def stripe(folder, height, camera):
    # Upper half dark, lower half bright. A black padding stripe must disappear.
    results = []
    shots = recorder.VideoPhotos(height, camera, folder, results.append)
    raw = (bytes([38]) * (shots.width * height // 2) + bytes([203]) * (shots.width * height // 2) +
           bytes([16]) * ((shots.padded-height) * shots.width) + bytes([128]) * (shots.size // 3))
    assert shots.request() and not shots.request()
    shots.requested.clear()
    shots.deliver(raw)
    shots.finish()
    assert not shots.request()
    path, = results
    assert path.stat().st_mode & 0o777 == 0o600
    data = decode(path)
    assert len(data) == shots.width * height
    first, last = data[0], data[height - 1]
    if camera == 'front':
        first, last = last, first
    assert first > 180 and 10 < last < 50


with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    for camera in recorder.CAMERAS:
        stripe(folder, 1080, camera)
    stripe(folder, 2160, 'main')
    assert save_jpeg(folder, 'existing', b'first').read_bytes() == b'first'
    assert save_jpeg(folder, 'existing', b'next').name == 'existing-1.jpg'
    assert (folder / 'existing.jpg').read_bytes() == b'first'
    for failure in ('short', 'invalid', 'storage', 'stop'):
        results = []
        shots = recorder.VideoPhotos(1080, 'main', folder, results.append)
        assert shots.request()
        if failure != 'stop':
            shots.requested.clear()
            jpeg = b'invalid' if failure == 'invalid' else b'\xff\xd8ok\xff\xd9'
            with patch('subprocess.run', return_value=sp.CompletedProcess([], 0, stdout=jpeg)), \
                    patch('frames.save_jpeg', side_effect=OSError('full')) as save:
                shots.deliver(b'bad' if failure == 'short' else bytes(shots.size))
                shots.finish()
                assert save.called == (failure == 'storage')
        else:
            shots.finish()
        assert results == [None] and not shots.saved and shots.failed == 1

    stop = threading.Event()
    results = []
    preview = []
    shots = recorder.VideoPhotos(1080, 'main', folder, results.append)

    def frame(data):
        preview.append(len(data))
        if len(preview) == 2:
            assert shots.request()
        if results and len(preview) >= 9:
            stop.set()

    pipeline = recorder.pipeline(1080, live=True, photos=True)
    split = pipeline[pipeline.index('tee name='):pipeline.index('v4l2h264enc')]
    desc = ('videotestsrc is-live=true ! video/x-raw,format=NV12,width=1920,height=1088,'
            'framerate=30/1 ! ' + split + 'fakesink sync=false')
    gst_run.run(desc, 5, on_frame=frame, stop=stop, shots=shots)
    shots.finish()
    assert stop.is_set() and len(results) == 1 and len(decode(results[0])) == 1920 * 1080
    assert 'name=photo' not in recorder.pipeline(1080, live=True)
    print('PASS crop, rotation, private files, collisions, errors, stop, preview and live frame')
