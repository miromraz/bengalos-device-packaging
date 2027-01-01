# SPDX-License-Identifier: GPL-3.0-or-later
"""The voice control of the stock camera app: some words take a photo. Samsung's own detector listens in a closed box, nothing is kept."""
from pathlib import Path
import subprocess
import sys
import threading

import beauty

ROOT = Path.home() / '.local/lib/a52-voice/root'
LOUD = ROOT.parents[1] / 'a52-sound/root'       # Samsung's sound processing: with it, words may be half as loud
WORDS = 'Smile', 'Cheese', 'Capture', 'Shoot'
SOUND = 'parec', '--client-name=A52 Photo', '--format=s16le', '--latency-msec=50'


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
        chain = [[*SOUND, '--rate=48000', '--channels=2'], beauty.sandbox(LOUD, '/h/sound', 'voice')]
        if not (LOUD / 'h/sound').is_file():
            chain = [[*SOUND, '--rate=16000', '--channels=1']]
        parts = []
        try:
            for command in *chain, beauty.sandbox(ROOT, '/h/voice'):
                parts.append(subprocess.Popen(command, stdin=parts[-1].stdout if parts else None, stdout=subprocess.PIPE))
        except OSError:
            for part in parts:
                part.kill()
                part.wait()
            raise
        for part in parts[:-1]:
            part.stdout.close()     # they end with the detector
        ear = parts[-1]
        self.parts = tuple(parts)
        threading.Thread(target=self.listen, args=(ear,), daemon=True).start()

    def listen(self, ear):
        with ear.stdout as heard:
            for word in heard:
                if word.decode().strip() in WORDS and ear in self.parts:
                    self.then()
        if ear in self.parts:       # it stays silent until the camera opens again
            print('voice: the detector ended', file=sys.stderr, flush=True)
