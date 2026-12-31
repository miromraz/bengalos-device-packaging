# SPDX-License-Identifier: GPL-3.0-or-later
"""The voice control of the stock camera app: some words take a photo. Samsung's own detector listens in a closed box, nothing is kept."""
from pathlib import Path
import subprocess
import sys
import threading

import beauty

ROOT = Path.home() / '.local/lib/a52-voice/root'
WORDS = 'Smile', 'Cheese', 'Capture', 'Shoot'
SOUND = 'parec', '--client-name=A52 Photo', '--format=s16le', '--rate=16000', '--channels=1', '--latency-msec=50'


class Voice:
    """want(True) opens the microphone. then() is called from another thread for each of the WORDS."""
    parts = ()

    def __init__(self, then):
        self.then = then

    def want(self, wanted):
        if wanted == bool(self.parts):
            return
        if not wanted:
            parts, self.parts = self.parts, ()
            for part in parts:
                part.kill()
                part.wait()
            return
        sound = subprocess.Popen(SOUND, stdout=subprocess.PIPE)
        ear = subprocess.Popen(beauty.sandbox(ROOT, '/h/voice'), stdin=sound.stdout, stdout=subprocess.PIPE, text=True)
        sound.stdout.close()        # it ends with the detector
        self.parts = sound, ear
        threading.Thread(target=self.listen, args=(ear,), daemon=True).start()

    def listen(self, ear):
        with ear.stdout as heard:
            for word in heard:
                if word.strip() in WORDS and ear in self.parts:
                    self.then()
        if ear in self.parts:       # it stays silent until the camera opens again
            print('voice: the detector ended', file=sys.stderr, flush=True)
