#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The level of A52 Photo: Samsung's limits, a stand-in for the sensor, and what is drawn. Needs no camera."""
import math
from pathlib import Path
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'photos'))
import gi
gi.require_version('Gdk', '4.0')
gi.require_version('Gsk', '4.0')
gi.require_version('Gtk', '4.0')
from gi.repository import GLib, Gsk, Gtk
import level

G = 9.81


def held(turn, tilt=90):
    """The sensor's values for a phone turned on the screen's plane and tilted"""
    a, b = math.radians(turn), math.radians(tilt)
    return G * math.sin(a) * math.sin(b), G * math.cos(a) * math.sin(b), G * math.cos(b)


assert [round(v, 6) for v in level.horizon(*held(0))] == [0, 0, 1]
assert [round(v, 6) for v in level.horizon(*held(-85))] == [-85, -90, 1]
assert round(level.horizon(*held(17.5))[2], 6) == .5
assert level.horizon(*held(22)) is None and level.horizon(*held(22), True) and level.horizon(*held(26), True) is None
assert level.horizon(*held(90, 45)) is None and level.horizon(*held(90, 45), True) and level.horizon(*held(0, 39), True) is None
assert level.horizon(*held(180)) is None
assert level.down(0, 0) == (0, 0, 1, True) and level.down(2.8, 0) is None and level.down(0, 3.2, True)
assert [round(v, 6) for v in level.down(1.375, -1.375)[:2]] == [-27, -27]

loop, one = GLib.MainLoop(), level.Level()
values = ['X=0.0 Y=9.8 Z=0.1 m/s²', 'X=1.0 Y=9.8 Z=0.1 m/s²']
code = 'import sys, time; [print("Accelerometer sensor measurement: " + v, flush=True) or time.sleep(.2) for v in sys.argv[1:]]'
level.SENSOR = sys.executable, '-c', code, *values
one.run(True)
one.run(True)
seen = []
GLib.timeout_add(10, lambda: seen.append((one.line, one.sensor)) or bool(one.sensor) or loop.quit())
GLib.timeout_add_seconds(5, loop.quit)
loop.run()
lines = [line for line, _ in seen if line]
assert lines[0][0] == 0 and 3 < lines[-1][0] < 5, lines
assert one.sensor is None and one.line is None, 'the end of the sensor must end the level'
level.SENSOR = '/nowhere/ssccli',
one.run(True)
assert one.sensor is None


def node(front=False, line=None, disc=None):
    one.line, one.disc, snapshot = line, disc, Gtk.Snapshot()
    one.draw(snapshot, 360, 480, front)
    return snapshot.to_node()


def box(**state):
    return node(**state).get_bounds()


def yellow(**state):
    return b'rgb(255,203,12)' in node(**state).serialize().get_data()


assert yellow(line=(1, 0, 1)) and not yellow(line=(3, 0, 1)) and node(front=True, line=(1, 0, 1)) is None
assert round(box(line=(0, 0, 1)).size.width) == 120 and round(box(line=(90, 90, 1)).size.height) == 160
assert round(box(disc=(0, 0, 1, True)).size.width) == 26 and round(box(disc=(50, 0, .3, False)).size.width) == 73

heard = []
hold = level.Hold(lambda: heard.append(hold.turn))
for word in ('left-up', 'undefined', 'right-up', None, 'normal'):
    hold.service = SimpleNamespace(get_cached_property=lambda name: word and GLib.Variant('s', word))
    hold.look()
assert heard == [90, 90, 270, 270, 0]
print('ok')
