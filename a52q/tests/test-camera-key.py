#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Which presses of the power key open the camera"""
from importlib.machinery import SourceFileLoader
from pathlib import Path
import sys

sys.dont_write_bytecode = True
key = SourceFileLoader('key', str(Path(__file__).resolve().parents[1] / 'camera-key' / 'a52-camera-key')).load_module()


def opened(*presses):
    """How often, by the seconds of the presses"""
    return len(list(key.twice((int(t), round(t % 1 * 1e6), 1, key.POWER, value) for p in presses for t, value in ((p, 1), (p + .05, 0)))))


assert opened(1, 1.2) == 1
assert opened(1, 1.4) == 0                      # too slow
assert opened(1, 1.4, 1.6) == 1
assert opened(1, 1.1, 1.2, 1.3) == 2            # four are two pairs
assert opened(1, 1.1, 1.2) == 1
assert opened(1.9, 2.1) == 1                    # over a full second
assert opened(5, 4.9) == 0                      # the clock was set back
down = [(1, 0, 1, key.POWER, 1), (1, 9, 1, key.POWER, 0), (1, 200000, 1, key.POWER, 1)]
assert not list(key.twice(down))                # the second one is still held
assert not list(key.twice([(1, 0, 1, 114, 1), (1, 9, 1, 114, 1), (1, 9, 0, 0, 0), (1, 9, 1, 114, 0)]))      # another key
print('PASS camera key')
