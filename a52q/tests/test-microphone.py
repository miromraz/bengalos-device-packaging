#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The sound of a pipeline goes through the box, comes back at its place in time, and goes on without the box."""
import array
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).parents[1] / 'recording'))
import gst_run
import microphone

# Stands in for Samsung's program: twice as loud, 984 frames late, and it ends after 'last' answers
PROGRAM = '''import array, struct, sys
late, last = array.array('h', bytes(984 * 4)), int(sys.argv[1])
while last and (head := sys.stdin.buffer.read(4)):
    late.extend(2 * v for v in array.array('h', sys.stdin.buffer.read(4 * struct.unpack('<i', head)[0])))
    n = 2 * struct.unpack('<i', head)[0]
    sys.stdout.buffer.write(late[:n].tobytes()); sys.stdout.buffer.flush(); del late[:n]
    last -= 1'''

with tempfile.TemporaryDirectory() as work:
    work = Path(work)
    (work / 'h').mkdir()
    out = work / 'out'

    def record():
        gst_run.run(f'''audiotestsrc num-buffers=100 samplesperbuffer=480 wave=square freq=100 volume=0.1 !
            audio/x-raw,format=S16LE,rate=48000,channels=2 ! queue name=microphone ! audioconvert !
            tee name=t ! queue ! filesink location="{out}"  t. ! queue ! fakesink''')
        return array.array('h', out.read_bytes())

    microphone.ROOT = work
    plain = record()
    assert len(plain) == 96000 and max(plain) in range(3200, 3300)
    (work / 'h/sound').touch()
    microphone.BOX = [sys.executable, '-c', PROGRAM, '-1']
    loud = record()
    assert len(loud) == len(plain) and list(loud[2 * 984:]) == [2 * v for v in plain[:-2 * 984]]
    microphone.BOX = [sys.executable, '-c', PROGRAM, '50']
    half = record()
    assert half[:48000] == loud[:48000] and half[48000:] == plain[48000:], 'the plain sound after a fault'
print('ok')
