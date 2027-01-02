# SPDX-License-Identifier: GPL-3.0-or-later
"""
Shot suggestions: a detector in a closed box finds the better picture in what the back camera shows, and a disc shows the way.
With the disc in the ring and the phone straight it is reached. Shapes and numbers are those of Samsung's camera.
"""
import math
import struct
import sys
import threading
import time

from gi.repository import Graphene, Gsk, Pango, PangoCairo

import beauty
import scene
from level import colour

FOUND, REACHED, CENTRED, STRAIGHT, GONE, ON_THE_WAY, LOOKING = 1, 2, 3, 4, 5, 7, 8     # the detector's answers
DOWN = 10000            # in place of an angle: the phone looks at the ground
WHITE, YELLOW, LINE = '#fcfcfc', '#ffd90d', '#ffcb0c'


def tilt(place, down=False):
    """How far the horizon is turned from the nearest edge of the picture, clockwise in degrees, or DOWN"""
    if not place:
        return 0
    x, y, z = place
    if math.degrees(math.atan2(math.hypot(x, y), abs(z))) < (48 if down else 42):
        return DOWN
    return (math.degrees(math.atan2(x, y)) + 45) % 90 - 45


def smooth(part):
    part = max(0, min(1, part))
    return part * part * (3 - 2 * part)


class Guide:
    """look() gets every viewfinder picture. 'size' is the part of it that the viewfinder shows."""
    wanted = busy = off = False
    turn = next = state = run = told = 0
    size, move, angle = (1440, 1080), (0, 0), 0
    faces = ()          # left, top, width and height of each as parts of the viewfinder picture
    since = found = 0
    before = seen = b''

    def __init__(self, level):
        self.level, self.box = level, beauty.Box(scene.ROOT, '/h/compose')

    def want(self, wanted):
        wanted = wanted and not self.off
        if wanted != self.wanted:
            self.wanted = wanted
            self.again()

    def again(self, pause=0):
        """From the start. An answer that is still on its way does not count."""
        self.run += 1
        self.before, self.seen, self.next = b'', b'', time.monotonic() + pause
        self.show(0)

    def show(self, state):
        if state != self.state:
            self.state, self.since = state, time.monotonic()
            if state == FOUND:
                self.found = self.since

    def look(self, pixels, width, height, planes):
        now = time.monotonic()
        if not self.wanted or self.busy or self.off or now < self.next:
            return
        points = b''
        if self.state in (0, GONE, LOOKING):
            self.next = now + scene.CALM
            points = bytes(pixels[planes[0]:planes[0] + planes[1] * height:scene.STEP])
            calm, self.before = not scene.moved(points, self.before), points
            if self.seen and not scene.moved(points, self.seen):
                return          # it has nothing better to say about this picture
            self.seen = b''
            self.show(LOOKING)
            if not calm:
                return
        self.busy = True
        threading.Thread(target=self.read, args=(self.run, points, pixels, width, height, planes, self.faces), daemon=True).start()

    def read(self, run, points, pixels, width, height, planes, faces):
        try:
            w, h = self.size
            left, top = (max(0, whole - part) // 4 * 2 for whole, part in ((width, w), (height, h)))
            part = planes[0] + top * planes[1] + left, planes[1], planes[2] + top // 2 * planes[3] + left, planes[3]
            fresh, self.told = run != self.told, run
            boxes = [(max(0, round(x * width) - left), max(0, round(y * height) - top), min(w, round((x + wide) * width) - left), min(h, round((y + high) * height) - top))
                     for x, y, wide, high in faces[:10]]
            boxes = [box for box in boxes if box[0] < box[2] and box[1] < box[3]]       # the others are not in sight
            head = struct.pack('<4ifi', w, h, (scene.UPRIGHT + self.turn) % 360, fresh, tilt(self.level.place, self.angle == DOWN), len(boxes))
            with self.box.lock:
                answer = self.box.ask(head, *(struct.pack('<4i', *box) for box in boxes), beauty.tight(pixels, w, h, part))
                state, x, y, angle, _ = struct.unpack('<i3fi', answer(20))
            if run == self.run:
                if state == GONE and (points or self.state == REACHED):     # nothing found, or reached and held for long
                    self.seen = points or bytes(pixels[planes[0]:planes[0] + planes[1] * height:scene.STEP])
                self.move, self.angle = (x, y), angle
                self.show(state)
        except (OSError, struct.error) as error:
            print('suggestions: viewfinder without them:', error, file=sys.stderr, flush=True)
            self.off = True
            self.show(0)
        finally:
            self.busy = False

    def draw(self, snapshot, width, height):
        """Over the viewfinder, which repaints this with every picture"""
        state, now = self.state, time.monotonic()
        if state in (0, GONE):
            return
        since, right, flat = now - self.since, state in (REACHED, CENTRED), self.angle == DOWN

        def disc(x, y, side, high, tint):
            shape = Gsk.RoundedRect()
            shape.init_from_rect(Graphene.Rect().init(x - side, y - high, 2 * side, 2 * high), high)
            snapshot.push_rounded_clip(shape)
            snapshot.append_color(tint, shape.bounds)
            snapshot.pop()

        def shade(text, opacity):
            tint = colour(text)
            tint.alpha = opacity
            return tint

        snapshot.save()
        snapshot.translate(Graphene.Point().init(width / 2, height / 2))
        if state == LOOKING:        # appears, then goes up and down between half and full
            swing = abs((since - .25) / .833 % 2 - 1)
            snapshot.push_opacity(smooth(since / .25) if since < .25 else .5 + smooth(swing) / 2)
        ring = Gsk.RoundedRect()
        ring.init_from_rect(Graphene.Rect().init(-20.43, -20.03, 40.86, 40.06), 20.03)
        if right:
            disc(0, 0, 20.43, 20.03, shade(YELLOW, .3644))
        snapshot.append_border(ring, [1] * 4, [colour(YELLOW if right else WHITE)] * 4)
        if state == LOOKING:
            snapshot.pop()
        if state == REACHED and since < .7:
            disc(0, 0, *[19.27 + 4.82 * min(1, since / .3)] * 2, shade(LINE, .25 * min(1, (.7 - since) / .4)))
        if state in (REACHED, STRAIGHT) and not flat:       # a line across the picture, along the horizon
            snapshot.save()
            snapshot.rotate(self.turn)
            far = (height if self.turn % 180 else width) / 2 - 20
            long = far * (1 - (1 - smooth(since / .4)) ** 2.5)
            for start in (20, -20 - long):
                snapshot.append_color(colour(LINE if state == REACHED else WHITE), Graphene.Rect().init(start, -.5, long, 1))
            snapshot.restore()
        elif state != LOOKING and not flat:
            snapshot.save()
            snapshot.rotate(self.angle)
            for start in (21, -31):
                snapshot.append_color(colour(WHITE), Graphene.Rect().init(start, -.5, 10, 1))
            snapshot.restore()
        if state in (FOUND, STRAIGHT, ON_THE_WAY):
            x, y = self.move
            since = now - self.found
            far = math.hypot(x, y) / (3 * height - 80)      # a unit is three points of the stock app's screen
            scale = 1 + .2 * smooth(1 - abs(since / .333 % 2 - 1)) if since < 1.332 else 1
            snapshot.translate(Graphene.Point().init(-y / 2000 * width, x / 2000 * height))
            disc(0, 0, 17.27 * scale, 16.93 * scale, shade('white', .7 * round(10 * (.2 + .6 * max(0, 1 - far))) / 10))
            if since < 2.2:
                text = Pango.Layout.new(PangoCairo.FontMap.get_default().create_context())
                font = Pango.FontDescription('Sans')
                font.set_absolute_size(11 * Pango.SCALE)
                text.set_font_description(font)
                text.set_text('Best shot')
                snapshot.rotate(-self.turn)
                snapshot.translate(Graphene.Point().init(-text.get_pixel_size().width / 2, 22))
                snapshot.append_layout(text, shade(WHITE, min(1, (2.2 - since) / .2)))
        snapshot.restore()
