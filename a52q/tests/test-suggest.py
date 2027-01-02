#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Shot suggestions of A52 Photo with a stand-in for Samsung's detector, and what is drawn. Needs no camera."""
import math
from pathlib import Path
import struct
import sys
import time
from types import SimpleNamespace

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / folder) for folder in ('photos', 'recording')]
import gi
for name, version in dict(Graphene='1.0', Gdk='4.0', Gsk='4.0', Gtk='4.0', PangoCairo='1.0').items():
    gi.require_version(name, version)
from gi.repository import Gdk, Graphene, Gsk, Gtk
import beauty
import scene
import suggest

# The state is the first pixel of the part that counts. The rest of the answer tells what the question was.
PROGRAM = '''
import struct, sys
into, out = sys.stdin.buffer, sys.stdout.buffer
while head := into.read(24):
    w, h, angle, flags, tilt, faces = struct.unpack('<4ifi', head)
    boxes = [struct.unpack('<4i', into.read(16)) for _ in range(faces)]
    data = into.read(w * h * 3 // 2)
    if boxes: tilt, faces = boxes[-1][0] * 1000 + boxes[-1][1], faces * 10000 + boxes[-1][2] * 100 + boxes[-1][3]
    if data[0] == 99 or len(set(data[:w * h])) > 1 or set(data[w * h:]) != {7}: break
    out.write(struct.pack('<i3fi', data[0], w * 1000 + h, angle * 10 + flags, tilt, faces)); out.flush()
'''
beauty.sandbox = lambda root, program, *numbers: [sys.executable, '-c', PROGRAM]
scene.CALM, scene.STEP = 0, 7
PLANES = 0, 64, 64 * 48, 64
FLAT, UPRIGHT = (0, .5, 9.8), (0, 9.8, 0)


def held(turn):
    return 9.8 * math.sin(math.radians(turn)), 9.8 * math.cos(math.radians(turn)), 0


for place, angle in ((None, 0), (UPRIGHT, 0), (held(5), 5), (held(-5), -5), (held(95), 5), (held(-93), -3), (held(178), -2), (FLAT, suggest.DOWN)):
    assert abs(suggest.tilt(place) - angle) < 1e-6, (place, suggest.tilt(place))
between = 0, 9.8 * math.sin(math.radians(45)), 9.8 * math.cos(math.radians(45))
assert suggest.tilt(between) == 0 and suggest.tilt(between, True) == suggest.DOWN, 'looking down ends later than it begins'

level = SimpleNamespace(place=held(2))
guide = suggest.Guide(level)
guide.size = 48, 40     # the viewfinder shows the middle of 64 x 48


def show(state, around=0, times=1):
    """Pictures with this in the part that counts"""
    row = bytes([around]) * 8 + bytes([state]) * 48 + bytes([around]) * 8
    plain = bytes([around]) * 64
    pixels = plain * 4 + row * 40 + plain * 4 + plain * 2 + (bytes(8) + bytes([7]) * 48 + bytes(8)) * 20 + plain * 2 + bytes(500)
    for _ in range(times):
        guide.look(pixels, 64, 48, PLANES)
        limit = time.monotonic() + 10
        while guide.busy and time.monotonic() < limit:
            time.sleep(.005)
    return guide.state


assert show(1, times=3) == 0 and not guide.box.process, 'looks without being asked'
guide.want(True)
assert show(1) == suggest.LOOKING and not guide.box.process, 'looks while the picture moves'
assert show(1) == suggest.FOUND
assert guide.move == (48040, 901) and abs(guide.angle - 2) < 1e-5, ('the wrong question', guide.move, guide.angle)
assert show(7) == suggest.ON_THE_WAY and guide.move[1] == 900, 'starts again with every picture'
assert show(2) == suggest.REACHED
assert show(5) == suggest.GONE and show(5, times=3) == suggest.GONE, 'looks again at the same picture'
assert show(60) == suggest.LOOKING and show(1, times=2) == suggest.FOUND
assert show(5) == suggest.GONE and show(60) == suggest.LOOKING and show(1, times=2) == suggest.FOUND, 'a lost target ends it'
guide.turn = 90
guide.again(.1)
assert guide.state == 0 and show(1, times=2) == 0, 'does not wait for the zoom'
time.sleep(.11)
assert show(5, times=2) == suggest.GONE and guide.move[1] == 1801
assert show(5, times=3) == suggest.GONE and show(50) == suggest.LOOKING
guide.faces = [(0, 0, .1, .05), (.5, .5, .25, .25), (0, .5, .25, .5)]      # the first is beside the part that counts, the last reaches over its edge
told, guide.box.ask = [], lambda *parts, real=guide.box.ask: told.append(parts) or real(*parts)
assert show(1, times=2) == suggest.FOUND and guide.angle == 20 and struct.unpack('<i', told[-1][0][-4:]) == (2,), (guide.angle, told[-1][0])
assert [struct.unpack('<4i', box) for box in told[-1][1:-1]] == [(24, 20, 40, 32), (0, 20, 8, 40)], told[-1][1:-1]
guide.faces = ()
assert show(7) == suggest.ON_THE_WAY and len(told[-1]) == 2
guide.want(False)
assert guide.state == 0 and show(1, times=2) == 0
guide.want(True)
assert show(99, times=2) == 0 and guide.off, 'goes on without the detector'
guide.want(True)
assert not guide.wanted
guide.box.close()

# What is drawn on a black picture of 360 x 480 units, with its middle at 180, 240
Gtk.init()
black = Gdk.RGBA()
black.parse('black')
renderer = Gsk.CairoRenderer()
renderer.realize(None)


def drawn(state, age=5., **values):
    guide = suggest.Guide(level)
    guide.state, guide.since, guide.found = state, time.monotonic() - age, time.monotonic() - age
    vars(guide).update(values)
    whole = Graphene.Rect().init(0, 0, 360, 480)
    snapshot = Gtk.Snapshot()
    snapshot.append_color(black, whole)
    guide.draw(snapshot, 360, 480)
    texture = renderer.render_texture(snapshot.to_node(), whole)
    if len(sys.argv) > 1:
        texture.save_to_png(f'{sys.argv[1]}/{state}-{age}-{values.get("turn", 0)}.png')
    pixels = Gdk.TextureDownloader.new(texture).download_bytes()[0].get_data()      # blue, green, red, alpha
    return lambda x, y: tuple(pixels[(y * 360 + x) * 4 + k] for k in (2, 1, 0))


def lit(*colours):
    return all(max(colour) > 60 for colour in colours)


def yellow(*colours):
    return all(red > 100 > 30 > blue for red, _, blue in colours)


for state in (0, suggest.GONE):
    look = drawn(state)
    assert not any(max(look(x, y)) for x in range(360) for y in range(0, 480, 5))
# The disc is where the move points to, in the sensor's axes: a quarter to the right is y = -500, a quarter down x = 500.
look = drawn(suggest.ON_THE_WAY, move=(500, -500), angle=0)
assert lit(look(270, 360), look(180 - 26, 240), look(180 + 26, 240), look(180, 220)) and not lit(look(180, 240)), 'disc, line and ring'
assert not lit(look(90, 120)) and not lit(look(100, 240)) and not lit(look(180, 240 - 26))
look = drawn(suggest.ON_THE_WAY, move=(500, -500), angle=90)
assert lit(look(180, 240 - 26)) and not lit(look(180 - 26, 240)), 'the short line follows the horizon'
look = drawn(suggest.ON_THE_WAY, move=(0, -500), angle=suggest.DOWN)
assert lit(look(270, 240)) and not lit(look(180 - 26, 240)), 'no line when the phone looks down'
look = drawn(suggest.REACHED, move=(0, 0), angle=0)
assert yellow(look(40, 240), look(320, 240)) and lit(look(180, 240)) and not lit(look(180, 100)), 'a yellow line across'
look = drawn(suggest.REACHED, angle=0, turn=90)
assert yellow(look(180, 40), look(180, 440)) and not lit(look(40, 240)), 'up and down when the phone lies on its side'
look = drawn(suggest.REACHED, age=.05, angle=0)
assert not lit(look(40, 240)), 'the line grows'
look = drawn(suggest.STRAIGHT, move=(500, 0), angle=0)
assert lit(look(40, 240), look(180, 360)) and not yellow(look(40, 240))
look = drawn(suggest.CENTRED, move=(0, 0), angle=10)
assert lit(look(180, 240)) and not lit(look(40, 240)) and not lit(look(180 - 40, 240))
look = drawn(suggest.LOOKING)
assert lit(look(180, 220)) and not lit(look(180, 240)) and not lit(look(180 - 26, 240)), 'only the ring'
look = drawn(suggest.FOUND, age=1., move=(0, -500), angle=0)
assert any(lit(look(x, y)) for x in range(245, 295) for y in range(263, 276)), 'the words under the disc'
renderer.unrealize()
print('ok')
