# SPDX-License-Identifier: GPL-3.0-or-later
"""
The scene optimizer of the stock camera app. Its detector says what is in the viewfinder, and its tone mapping finishes the
photo for that. It also finishes every HDR photo of the back cameras. Other detectors find the dish in Food mode and an open palm
in front of a selfie. Samsung's own libraries do all this in a closed box.
"""
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import threading
import time

import beauty
import pro

ROOT = Path.home() / '.local/lib/a52-scene/root'
TEXT, FLOWER = 2, 4     # the detector's numbers for them
COLOURS = ROOT.parent / 'colours.json'      # {"the detector's number": [red, blue]}, private like the libraries beside it
UPRIGHT, SELFIE = 90, 270       # the pictures of the back cameras and of Front lie on their side
OFTEN = .1              # seconds between two looks for a palm. ponytail: stock looks at every picture it has time for.
AGAIN, CALM = 1.5, .3   # seconds from one look to the next, as on stock, and how long the picture has to stay the same
STEP, MOVED = 9973, 8   # every so many pixels, and how much their mean change means a new picture
FOCUS, LATE = .7, 3     # Food: how long the camera focuses on a touched point, and when the search is given up
SMALL, LARGE = .32, .48 # Food: the circle for a dish that is too small or too large, against the long side of the picture
HDR = 6, 9, 10          # the kinds of photo that always get the tone mapping, the second digit
FLASH = 2
BRIGHT, DARK = 230, 470  # lux index: below the first HDR is a scene of its own, from the second on everything is a night scene
BRIGHT_HDR, NIGHT = 10000, 10003
CAMERAS = dict(main=(0, 3.715), wide=(50, 3.23), macro=(54, 3.625))     # stock's number, and its exposure value for 1 s at gain 1


def moved(points, before):
    return len(points) != len(before) or sum(abs(a - b) for a, b in zip(points, before)) > MOVED * len(points)


class Detector:
    """look() gets every viewfinder picture. 'scene' is the number of what it shows, 0 for nothing special."""
    wanted = busy = off = False
    turn = scene = next = 0
    before = seen = b''

    def __init__(self):
        self.box = beauty.Box(ROOT, '/h/scene')
        try:
            self.colours = {int(scene): tuple(gains) for scene, gains in json.loads(COLOURS.read_text()).items()}
        except (OSError, ValueError):
            self.colours = {}

    def want(self, wanted):
        self.wanted = wanted
        if not wanted:
            self.scene, self.seen = 0, b''

    def look(self, pixels, width, height, planes):
        if not self.wanted or self.busy or self.off or time.monotonic() < self.next:
            return
        self.next = time.monotonic() + CALM
        points = bytes(pixels[planes[0]:planes[0] + planes[1] * height:STEP])
        calm, self.before = not moved(points, self.before), points
        # ponytail: stock looks again after the lens or the exposure moved. That needs the camera's state here.
        if calm and moved(points, self.seen):
            self.seen, self.busy = points, True
            threading.Thread(target=self.read, args=(pixels, width, height, planes), daemon=True).start()

    def read(self, pixels, width, height, planes):
        try:
            with self.box.lock:
                answer = self.box.ask(struct.pack('<3i', width, height, (UPRIGHT + self.turn) % 360), beauty.tight(pixels, width, height, planes))
                scene, *_ = struct.unpack('<5i', answer(20))
            if self.wanted:
                self.scene = scene
        except (OSError, struct.error) as error:
            print('scene: viewfinder without it:', error, file=sys.stderr, flush=True)
            self.scene, self.off = 0, True
        finally:
            self.next = time.monotonic() + AGAIN
            self.busy = False


class Dish:
    """Food: find() asks for the dish around a touched point, look() gets every viewfinder picture. then(point, middle, size) is
    called from another thread, with parts of the picture, the size as the circle's width against the long side."""
    spot = None
    busy = off = False
    before = b''

    def __init__(self, then):
        self.then, self.box = then, beauty.Box(ROOT, '/h/food')

    def find(self, spot):
        self.since, self.before, self.spot = time.monotonic(), b'', spot
        self.next = self.since + FOCUS

    def look(self, pixels, width, height, planes):
        spot, now = self.spot, time.monotonic()
        if not spot or self.busy or self.off or now < self.next:
            return
        self.next = now + CALM
        points = bytes(pixels[planes[0]:planes[0] + planes[1] * height:STEP])
        calm, self.before = not moved(points, self.before), points
        if calm or now > self.since + LATE:
            self.spot = None
            if calm:
                self.busy = True
                threading.Thread(target=self.read, args=(spot, pixels, width, height, planes), daemon=True).start()

    def read(self, spot, pixels, width, height, planes):
        try:
            with self.box.lock:
                answer = self.box.ask(struct.pack('<4i', width, height, int(spot[0] * width), int(spot[1] * height)),
                                      beauty.tight(pixels, width, height, planes))
                box = struct.unpack('<4i', answer(16))
            self.then(spot, *circle(box, spot, width, height))
        except (OSError, struct.error) as error:
            print('food: the circle stays:', error, file=sys.stderr, flush=True)
            self.off = True
        finally:
            self.busy = False


class Palm:
    """look() gets every viewfinder picture of Front, and then() is called from another thread while they show an open palm."""
    wanted = busy = off = False
    turn = next = 0

    def __init__(self, then):
        self.then, self.box = then, beauty.Box(ROOT, '/h/hand')

    @property
    def due(self):
        return self.wanted and not self.busy and not self.off and time.monotonic() >= self.next

    def look(self, pixels, width, height, planes):
        if self.due:
            self.ask((SELFIE - self.turn) % 360, pixels, width, height, planes)

    def look_rgb(self, pixels):
        """The same with the small viewfinder of Portrait, which is upright and a mirror"""
        if self.due:
            try:
                self.ask(self.turn, pro.nv12(pixels, 360, 480), 360, 480, (0, 360, 360 * 480, 360))
            except OSError:         # no libyuv
                self.off = True

    def ask(self, *picture):
        self.busy, self.next = True, time.monotonic() + OFTEN
        threading.Thread(target=self.read, args=picture, daemon=True).start()

    def read(self, turn, pixels, width, height, planes):
        try:
            with self.box.lock:
                answer = self.box.ask(struct.pack('<3i', width, height, turn), beauty.tight(pixels, width, height, planes))
                palms, *_ = struct.unpack('<5i', answer(20))
            if palms:
                self.then()
        except (OSError, struct.error) as error:
            print('palm: only with the button:', error, file=sys.stderr, flush=True)
            self.off = True
        finally:
            self.busy = False


def circle(box, spot, width, height):
    """Middle and size for the dish in this box: the stock camera's rules (FoodNodeBase.checkFoodResultRegion, FoodPresenter)"""
    left, top, right, bottom = box
    wide, high = right - left, bottom - top
    middle = [(a + b) // 2 / size if a + b > 1 else point for a, b, point, size in
              ((left, right, spot[0], width), (top, bottom, spot[1], height))]
    size = LARGE if max(wide, high) > width else SMALL if min(wide, high) < .2 * width else high / width
    return tuple(min(place, 1) for place in middle), size


class Tone:
    """Finishes a photo of the back cameras, then it goes on to beauty and the filter."""
    iso, shot = 200, None       # publish() of a52-photo tells both

    def __init__(self, scene, then):
        self.scene, self.then = scene, then

    def choice(self):
        """The scene for the tone mapping, or None without it: the rules of the stock exposure library
        (QcAECProcessPackOutput, QcAecProcessSetDynamicShotExtraInfo)"""
        shot, scene = self.shot, self.scene
        kind = int(shot['kind'], 16) if shot.get('kind', '').startswith('0x') else 0
        hdr, lux = kind >> 4 & 15 in HDR, shot.get('lux', 0)
        if lux >= DARK and shot['camera'] != 'macro':
            scene = NIGHT
        elif hdr and not scene and lux < BRIGHT:
            scene = BRIGHT_HDR
        return scene if hdr or 0 < scene < NIGHT and not shot['flash'] and kind != FLASH else None

    def apply_nv12(self, path, width, height):
        shot, scene = self.shot, self.choice()
        if scene is not None:
            number, one = CAMERAS[shot['camera']]
            bright = one - math.log2(shot['exposure'] / 1e6) - math.log2(max(shot['gain'], 1))
            try:
                with open(path, 'r+b') as photo:
                    beauty.change(ROOT, '/h/tone', (photo.fileno(),), width, height, number, shot.get('zoom', 1), scene,
                                  shot['gain'], shot.get('drc', 1), bright)
            except (OSError, subprocess.SubprocessError) as error:
                print('scene: photo without it:', error, file=sys.stderr, flush=True)
        if self.then:
            if hasattr(self.then, 'iso'):
                self.then.iso = self.iso
            self.then.apply_nv12(path, width, height)
