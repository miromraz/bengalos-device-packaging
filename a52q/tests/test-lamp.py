#!/usr/bin/env python3
"""The lamp goes off with the app, even if it was killed. Nobody else's light goes off."""
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

photos = Path(__file__).resolve().parent.parent / 'photos'
if len(sys.argv) > 1:
    sys.path.insert(0, str(photos))
    import finder
    lamp = Path(sys.argv[1])
    finder.torch(lamp, True)
    assert lamp.read_text() == '8'
    if sys.argv[2] == 'off':
        finder.torch(lamp, False)
        assert lamp.read_text() == '0' and not finder.torch.helper
        lamp.write_text('5')        # the Torch tile
    print('ready', flush=True)
    time.sleep(30)
with tempfile.TemporaryDirectory() as folder:
    for state, left in ('on', '0'), ('off', '5'):
        lamp = Path(folder) / state
        app = subprocess.Popen([sys.executable, __file__, lamp, state], stdout=subprocess.PIPE, text=True)
        assert app.stdout.readline() == 'ready\n'
        app.send_signal(signal.SIGKILL)
        app.wait()
        time.sleep(.3)
        assert lamp.read_text().strip() == left, (state, lamp.read_text())
print('PASS')
