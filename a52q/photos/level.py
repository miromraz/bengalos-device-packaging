# SPDX-License-Identifier: GPL-3.0-or-later
"""
The level that comes with the grid lines: a line that stays with the horizon, and a disc when the phone looks straight down.
Numbers and shapes are those of Samsung's camera.
"""
import math
import os
import re
import subprocess

from gi.repository import Gdk, Gio, GLib, Graphene, Gsk

# It does not notice when nobody reads any more, so it ends with the app.
SENSOR = '/usr/bin/setpriv', '--pdeathsig', 'TERM', '/usr/bin/ssccli', '--sensor', 'accelerometer', '--timeout', '86400'
VALUES = re.compile(rb'X=(\S+) Y=(\S+) Z=(\S+) ')
SIDE, REACH = 27, 2.75      # of the disc's picture, and how far from straight down it shows, in m/s²


def horizon(x, y, z, shown=False):
    """The line's angle on the screen, the way up that is meant, and the opacity. None if the phone leans too far."""
    angle = math.degrees(math.atan2(x, y))
    way = min((0, 90, -90), key=lambda way: abs(angle - way))
    off, tilt = abs(angle - way), math.degrees(math.atan2(abs(x) if way else y, z))
    if off >= (25 if shown else 20) or abs(tilt - 90) > (50 if shown else 40):
        return None
    return angle, way, min(1, 1 - (off - 10) / 15)


def down(x, y, shown=False):
    """Where the disc is, from the middle, and its opacity. None if the phone does not look down."""
    radius = math.hypot(x, y)
    if radius >= (3.3 if shown else REACH):
        return None
    return -2 * SIDE / REACH * x, 2 * SIDE / REACH * y, 1 - radius * .8 / REACH, radius < .16


def colour(text):
    value = Gdk.RGBA()
    value.parse(text)
    return value


class Hold:
    """How far the phone is turned to the right, in degrees. The desktop's sensor service knows, also while the screen stays upright."""
    NAME, PATH = 'net.hadess.SensorProxy', '/net/hadess/SensorProxy'
    TURNS = {'normal': 0, 'left-up': 90, 'bottom-up': 180, 'right-up': 270}
    turn, service = 0, None

    def __init__(self, changed):
        self.changed = changed

    def run(self, wanted):
        if self.service:
            self.service.call(('Claim' if wanted else 'Release') + 'Accelerometer', None, Gio.DBusCallFlags.NONE, 3000, None, self.asked)
        elif wanted:
            Gio.DBusProxy.new_for_bus(Gio.BusType.SYSTEM, Gio.DBusProxyFlags.NONE, None, self.NAME, self.PATH, self.NAME, None, self.found)

    def found(self, _source, result):
        try:
            self.service = Gio.DBusProxy.new_for_bus_finish(result)
        except GLib.Error as error:
            print(f'Photos stay upright: {error.message}', flush=True)
            return
        self.service.connect('g-properties-changed', self.look)
        self.look()
        self.run(True)

    def asked(self, service, result):
        try:
            service.call_finish(result)
        except GLib.Error as error:
            print(f'Photos stay upright: {error.message}', flush=True)

    def look(self, *_):
        value = self.service.get_cached_property('AccelerometerOrientation')
        self.turn = self.TURNS.get(value and value.get_string(), self.turn)     # flat on a table it says nothing new
        self.changed()


class Level:
    sensor = line = disc = place = None

    def run(self, wanted):
        if wanted == bool(self.sensor):
            return
        if wanted:
            try:
                self.sensor = subprocess.Popen(SENSOR, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            except OSError as error:
                print(f'Level: {error}', flush=True)
                return
            os.set_blocking(self.sensor.stdout.fileno(), False)
            self.timer = GLib.timeout_add(60, self.look)
        else:
            GLib.source_remove(self.timer)
            self.sensor.kill()
            self.sensor.communicate()
            self.sensor = self.line = self.disc = self.place = None

    def look(self):
        try:
            data = os.read(self.sensor.stdout.fileno(), 1 << 16)
        except BlockingIOError:
            return True
        if not data:
            print('Level: the sensor stopped', flush=True)
            self.run(False)
            return False
        if values := VALUES.findall(data):
            new = [float(value) for value in values[-1]]
            self.place = [.3 * a + .7 * b for a, b in zip(self.place or new, new)]
            self.line = horizon(*self.place, bool(self.line))
            self.disc = down(*self.place[:2], bool(self.disc))
        return True

    def draw(self, snapshot, width, height, front):
        """In the middle of the viewfinder, which repaints this with every picture. Front has no line."""
        snapshot.save()
        snapshot.translate(Graphene.Point().init(width / 2, height / 2))
        if self.line and not front:
            angle, way, opacity = self.line
            right = abs(angle - way) <= 2
            long = (height if way else width) / 3
            for turn, tint in (way, '#ffffff80'), (angle, '#fcfcfc'):
                tint = colour('#ffcb0c' if right else tint)
                tint.alpha *= opacity
                snapshot.save()
                snapshot.rotate(turn)
                snapshot.append_color(tint, Graphene.Rect().init(-long / 2, -.5, long, 1))
                snapshot.restore()
        if self.disc:
            x, y, opacity, right = self.disc
            snapshot.push_opacity(1 if right else opacity)
            ring, spot = Gsk.RoundedRect(), Gsk.RoundedRect()
            ring.init_from_rect(Graphene.Rect().init(-13, -13, 26, 26), 13)
            snapshot.append_border(ring, [1.18] * 4, [colour('#ffcb0c' if right else '#fcfcfce6')] * 4)
            if right:
                x = y = 0
            spot.init_from_rect(Graphene.Rect().init(x - 10.24, y - 10.24, 20.48, 20.48), 10.24)
            snapshot.push_rounded_clip(spot)
            snapshot.append_color(colour('#ffcb0c80' if right else '#fcfcfc80'), spot.bounds)
            snapshot.pop()
            snapshot.pop()
        snapshot.restore()
