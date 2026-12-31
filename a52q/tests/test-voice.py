#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Voice control: the microphone is open only while it is wanted, and only the photo words count."""
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).parents[1] / 'photos'))
import voice

heard = []
voice.SOUND = 'yes',
voice.beauty.sandbox = lambda *_: ['sh', '-c', 'echo Smile; echo "Record Video"; echo Shoot; exec sleep 60']
ears = voice.Voice(lambda: heard.append(1))
ears.want(False)
assert not ears.parts
for turn in 1, 2:
    ears.want(True)
    parts = ears.parts
    ears.want(True)
    assert ears.parts == parts, 'opened twice'
    limit = time.monotonic() + 5
    while len(heard) < 2 * turn and time.monotonic() < limit:
        time.sleep(.01)
    time.sleep(.1)
    assert len(heard) == 2 * turn, heard
    assert all(part.poll() is None for part in parts)
    ears.want(False)
    assert all(part.poll() is not None for part in parts) and not ears.parts, 'still listening'

voice.beauty.sandbox = lambda *_: ['true']      # a detector that ends at once: the microphone closes too, and nothing starts again
ears.want(True)
assert ears.parts[0].wait(5) and ears.parts[1].wait(5) == 0
ears.want(True)
assert ears.parts[1].poll() == 0
ears.want(False)
print('ok')
