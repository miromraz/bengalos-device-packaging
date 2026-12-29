"""Host-only controller and failure tests. No camera, microphone or helper required."""
from pathlib import Path
import socket
import subprocess as sp
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'recording'))
import gyro_record as gyro
import recorder


class Fake:
    returncode = 0

    def __init__(self, count, ahead=9):
        self.data = (''.join(f'encode {i+1} {i*33333333+1000000000}\n' for i in range(count))
                     + f'{count+ahead} inputs 0 projections {count} crops 0 warps {count} outputs \nLIVE PASS\n').encode()

    def communicate(self, timeout):
        return self.data, None


class Controller(unittest.TestCase):
    def setUp(self):
        self.view, self.cam = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.addCleanup(self.view.close)
        self.addCleanup(self.cam.close)

    def test_manual(self):
        stop = threading.Event()
        stop.set()
        self.cam.send(bytes(gyro.SIZE))
        self.assertEqual(len(gyro.drive(Fake(14), self.view, 60, self.fail, stop)), 14)
        self.assertEqual(self.cam.recv(1), b'S')

    def test_super_steady(self):
        stop = threading.Event()
        stop.set()
        self.assertEqual(len(gyro.drive(Fake(14, 20), self.view, 60, None, stop, ahead=20)), 14)
        with self.assertRaises(ValueError):
            gyro.drive(Fake(14, 9), self.view, 60, None, stop, ahead=20)
        self.assertFalse(gyro.available('front') or gyro.available('macro'))

    def test_short(self):
        with self.assertRaises(ValueError):
            gyro.drive(Fake(31), self.view, 1, None, None)

    def test_invalid_preview(self):
        self.cam.send(b'bad')
        with self.assertRaises(ValueError):
            gyro.drive(Fake(30), self.view, 1, self.fail, None)

    def test_deadline(self):
        with patch.object(gyro.time, 'monotonic', side_effect=[0, 27]), self.assertRaises(TimeoutError):
            gyro.drive(Fake(32), self.view, 1, None, None)

    def test_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'video.mp4'
            for camera, height, point in [('front', 1080, None), ('main', 2160, None), ('main', 1080, 1)]:
                with self.assertRaisesRegex(ValueError, 'main camera'):
                    recorder.record(out, height, 1, camera=camera, point=point, stabilize=True)
            with self.assertRaisesRegex(ValueError, 'main camera'), \
                    patch.object(gyro, 'hyperlapse_available', return_value=True):
                recorder.record(out, 1080, 1, camera='wide', hyperlapse=True)
            with patch.object(gyro, 'available', return_value=True):
                stop = threading.Event()
                stop.set()
                self.assertIs(recorder.record(out, 1080, 1, stabilize=True, stop=stop), False)
                self.assertFalse(list(out.parent.iterdir()))

                def failed(raw, *args):
                    raw.write(b'incomplete')
                    raw.flush()
                    raise sp.TimeoutExpired('worker', 12)

                with patch.object(gyro, 'capture', side_effect=failed), self.assertRaises(recorder.InterruptedCapture):
                    recorder.record(out, 1080, 1, stabilize=True)
                self.assertFalse(out.exists())
                self.assertEqual(len(recorder.pending(out.parent)), 1)


if __name__ == '__main__':
    unittest.main()
