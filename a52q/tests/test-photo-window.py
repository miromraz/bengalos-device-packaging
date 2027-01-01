"""Drive the installed A52 Photo window with the real camera, inside a private headless compositor.

main: Photo twice without reopening, Night, HDR, Pro, then close right after the shutter.
other: Front, Ultra-wide and Macro.
other-hdr: their HDR and Night modes, with the type the light asks for.
full: Main 64 MP, once more at a touched point, and Front 32 MP, with the full preview.
portrait: Portrait in the middle, at a touched point, then Photo.
zoom: Main at 1×, 2× and 10×, Ultra-wide from its button, then twice as near with two fingers, back to Main at 4×. The preview
must run at 30 per second, half of it in the dark, and show the middle of the 1× picture, and the JPEG hold it. Compared as 24 x 32 grey fields in memory.
Then a touch on the brightest and on the darkest part, which the exposure must follow, and a second one there to end it.
shapes: every shape, both angles of Front, both Portraits and the timer. The JPEG must have Samsung's size and show what the viewfinder showed,
more so than the sensor's whole picture.
burst: the shutter pulled down for 2 s with every camera, then a usual photo. Every third frame as on stock, all of the full size
and equally bright. Samsung takes no burst in the dark, then one photo each is right.
mine: Main without a filter, with one made from A52_PORTRAIT, and after deleting it
filter: Main without a filter, in grey with full and half strength, Warm, Front and a burst in grey. The viewfinder must follow at once
and the JPEG must have the same colours.
food: Main Food without the blur, with it, then with the circle dragged to another place and made smaller, warm. The JPEG must have
lost detail around the circle and not in it, and the colours of the viewfinder. Then without and with the blur at 2x.
flash: Main without flash, with it, automatic, 64 MP with it, then Pro with it and a white balance by hand, for a dark room. Says when the LED is on, how bright the photo is and
how that goes along the sensor's lines: a step there is the edge of the flash. It lights the LED.
selfie: Front without flash, with the white screen, with it because it is dark, then Night, which lights the screen by itself. Needs the phone's own desktop with the screen on and a dark room.
beauty: Front as it starts, with the strongest smoothness, then Main without beauty and with it. A52_PORTRAIT, an upright picture of
a face, goes to the engine instead of the camera's pictures. It must change in the viewfinder, at full speed, and in the photo.
codes: Main with a QR code in view, once more with the search switched off, then Front, where there is none. A52_PORTRAIT is then a
picture of a code for https://example.org/a52. The bar must show it, copy it and stay away afterwards, at full speed.
page: Main with a sheet of paper in view: a scan, one that is cancelled, then a photo with the search switched off. A52_PORTRAIT is
then a picture of a sheet with its corners at PAGE. It also takes the place of the photo for the scan.
scene: Main Photo with the scene optimizer, without it, then Main HDR. A52_PORTRAIT is then a picture of a cup and takes the place of
the photo, too. The first has to be finished for a drink, the second only as HDR, the third as HDR.
heif: HEIF chosen: Main, Front and Ultra-wide save such files of the full size, Main HDR still a JPEG, as on stock.
small: Macro with its steady light, Main with the large countdown and then the flash, a selfie Portrait with the white screen.
tips: Main with shot suggestions, then without them. A52_PORTRAIT is then an upright picture of a landscape, larger than the view, and
  the view moves towards the disc until it is reached.
flower: Main with the scene optimizer and without it in steady room light. A52_PORTRAIT is then a picture of a flower: the first photo
has to get 0.4 EV less.
hands: Pro with nothing, the shutter, ISO and both by hand. What is by hand has to be in the photo, and in steady light the other two
expose like the first, as far as the camera can.
near: Pro with the focus at 50 cm, at 12 cm and automatic again, each while the camera runs on. With a finger on the slider the edges are
green, at full speed.
meter: Pro with spot, matrix and centre-weighted metering, chosen while the camera runs on. The photo has to know it.
touch: Main in steady light. A touched place has to take back the brightness, to count for 4.5 s and to go when the lamp of the phone
changes the scene, which takes a dark room. A second one has to go with the photo.
lock: Main Photo without Auto HDR, by the phone's lamp. After a long press the photo must not change with the lamp, but by 1 EV with the
brightness at -1 EV, and a zoom must not end that. A touch of the padlock does, and the last photo goes by the lamp.
apart: Pro in steady light, the phone's own lamp. After a long press the exposure is pulled to the place that differs most, and has to follow that. The focus
pulled onto it makes them one again, at +1 EV. Then a lock with the focus by hand, one with the shutter by hand, which less
light must not change, and one of the focus alone, as shutter and ISO are set.
dish: Main Food, A52_PORTRAIT is then a picture of a dish: a touch beside its middle has to move the circle around it.
auto: Ultra-wide with Auto HDR, which has to take HDR as on stock, and without it, then Main with it, where the light decides.
The phone is said to be turned by another 90 degrees each time, which the photo has to know.
gif: the shutter pulled down for 2 s with Main and Front, set to make a GIF, then a usual photo.
take: a Quick take for 3 s with Main, one with Front where the finger lets go, then a usual photo. It records the microphone and deletes it.
extra: a start in the last mode, Front, with the wide angle, but not with 32 MP and a filter, which are not to be kept, and a photo with the extra shutter button after it was moved.
palm: Front with an open palm in view, which has to take a selfie after 2 s, then with Show palm switched off, when nothing may happen
for 4 s. A52_PORTRAIT is then a picture of a palm.
voice: Main, then Front, with a word instead of the shutter button. A52_PORTRAIT is then the word, raw sound of 16 kHz that is
mixed into the microphone's. Then a photo with the button and with Voice control off.
ev: Main as it is, at -1 EV and as it is again, in steady light, where Auto HDR should take HDR photos.
live: the app in front after a second in the background, where nothing may open the camera. Then it must run without a touch. It must
stop when another window comes in front, and run again when the app is back, also if that was only for an instant.
place: Main with location tags and the watermark. Needs Location switched on in the phone's settings. Says nothing about where it is.
group: Front with a stand-in for the face detector that sees two people: a selfie with the switch off stays narrow, with it on
the next one has to be wide, a third one that was made narrow by hand stays narrow.
hint: Main Photo in a dark room, which has to offer Night, then that mode through the button.
front: Front Portrait, then Front, then Portrait with the wide angle. Without a face in view the first must say so and stay plain.
A52_FACE, a file with an upright 360x480 RGB portrait, goes to the live blur instead of the camera's preview, for the rear
followed by the rows of the depth camera. Its background must then change.
"""
from fractions import Fraction
import json
import math
import os
import re
import socketserver
import struct
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import threading
from types import SimpleNamespace

if sys.argv[1:] not in (['main'], ['other'], ['other-hdr'], ['portrait'], ['front'], ['zoom'], ['full'], ['shapes'], ['burst'], ['filter'], ['food'], ['beauty'], ['codes'], ['flash'], ['selfie'], ['mine'], ['page'], ['scene'], ['tips'], ['small'], ['hint'], ['heif'], ['group'], ['flower'], ['hands'], ['near'], ['meter'], ['touch'], ['lock'], ['apart'], ['dish'], ['auto'], ['palm'], ['ev'], ['place'], ['gif'], ['take'], ['extra'], ['voice'], ['live']):
    raise SystemExit('usage: test-photo-window.py main|other|other-hdr|portrait|front|zoom|full|shapes|burst|filter|food|beauty|codes|flash|selfie|mine|page|scene|tips|small|hint|heif|group|flower|hands|near|meter|touch|lock|apart|dish|auto|palm|ev|place|gif|take|extra|voice|live')
assert Path('/proc/device-tree/model').read_bytes() == b'Samsung Galaxy A52\0'
assert os.environ['WLR_BACKENDS'] == 'headless' and os.environ['GDK_BACKEND'] == 'wayland'
tmp = Path(os.environ['XDG_RUNTIME_DIR']).resolve()
assert tmp.is_relative_to(Path('/run/user') / str(os.getuid()))
sys.path.insert(0, str(Path.home() / '.local/lib/a52-photo-ui'))
import a52_photo as photo

SIZE = {'photo': '4624,3468', 'night': '4624,3468', 'hdr': '4624,3468', 'pro': '4624,3468',
        'portrait': '4624,3468'}
FULL = {'main': '9248,6936', 'front': '6528,4896'}
OTHER = {'front': '3264,2448', 'wide': '4000,3000', 'macro': '2576,1932'}
main = sys.argv[1] == 'main'
plan = [('main', m) for m in ('photo', 'photo', 'night', 'hdr', 'pro', 'photo')] if main else \
    [('front', 'photo'), ('wide', None), ('macro', None)]
if sys.argv[1] == 'other-hdr':
    plan = [('front', 'hdr'), ('front', 'night'), ('wide', 'hdr'), ('wide', 'night'), ('macro', 'hdr')]
if sys.argv[1] == 'portrait':
    plan = [('main', 'portrait'), ('main', 'portrait'), ('main', 'photo')]
full = sys.argv[1] == 'full'
if full:
    plan = [('main', None), ('main', None), ('front', None)]
if sys.argv[1] == 'front':
    plan = [('front', 'portrait'), ('front', 'photo'), ('front', 'portrait')]
if sys.argv[1] == 'live':
    plan = [('main', 'photo')]
# Zoom of the lens, button, None: two fingers
zooms = [(1, 1), (2, 2), (10, 10), (1, .5), (2, None), (4, 4)] if sys.argv[1] == 'zoom' else []
if zooms:
    plan = [('main', 'photo')] * 3 + [('wide', None)] * 2 + [('main', 'photo')]
# Shape, zoom button (None: as it starts), size
shapes = [('9:16', None, '4624,2604'), ('1:1', None, '3472,3472'), ('Full', 2, '4624,2084'), ('9:16', None, '9248,5204'),
          ('1:1', None, '2992,2992'), ('Full', None, '2576,1160'), ('3:4', 0, '4000,3000'), ('9:16', 1, '3264,1836'),
          ('Full', None, '3264,1472'), ('1:1', None, '3472,3472')] \
    if sys.argv[1] == 'shapes' else []
if shapes:
    plan = [('main', 'photo')] * 3 + [('main', None), ('wide', None), ('macro', None)] + [('front', 'photo')] * 2 + [('front', 'portrait'), ('main', 'portrait')]
bursts = range(4) if sys.argv[1] == 'burst' else ()
if bursts:
    plan = [('main', 'photo'), ('front', 'photo'), ('wide', None), ('macro', None), ('main', 'photo')]
    # The list of plugins, which a phone in use has. Front is enlarged by GStreamer.
    subprocess.run(['gst-inspect-1.0', 'videoscale'], stdout=subprocess.DEVNULL, check=True, timeout=60)
# Filter, strength, how much colour is left
looks = [(None, 10, 1), ('Grayscale', 10, 0), ('Grayscale', 5, .5), ('Warm', 10, None), ('Grayscale', 10, 0), ('Grayscale', 10, 0)] \
    if sys.argv[1] == 'filter' else [(None, 10, 1), ('Filter 1', 10, None), (None, 10, 1)] if sys.argv[1] == 'mine' else []
if sys.argv[1] == 'mine':
    plan = [('main', 'photo')] * 3
elif looks:
    plan, bursts = [('main', 'photo')] * 4 + [('front', 'photo')] + [('main', 'photo')], [5]
food = sys.argv[1] == 'food'
if food:
    plan, SIZE['food'] = [('main', 'food')] * 5, SIZE['photo']
dish = sys.argv[1] == 'dish'
if dish:
    plan, SIZE['food'] = [('main', 'food')], SIZE['photo']
    # The touch, in parts of the sensor's picture, and the answer of Samsung's library for this picture in an emulator
    TOUCH, DISH = (.42, .5), (.416, .496, .381)
# Smoothness, None: as it starts
smooth = [None, 8, None, 8] if sys.argv[1] == 'beauty' else []
if smooth:
    plan = [('front', 'photo')] * 2 + [('main', 'photo')] * 2
codes = sys.argv[1] == 'codes'
if codes:
    plan = [('main', 'photo')] * 2 + [('front', 'photo')]
pages = sys.argv[1] == 'page'
PAGE = [(.18, .15), (.80, .18), (.88, .84), (.12, .80)]
if pages:
    plan = [('main', 'photo')] * 3
scenes = sys.argv[1] == 'scene'
if scenes:
    plan = [('main', 'photo')] * 2 + [('main', 'hdr')]
tips = sys.argv[1] == 'tips'
if tips:
    plan = [('main', 'photo')] * 2
bits = sys.argv[1] == 'small'
if bits:
    plan = [('macro', None), ('main', 'photo'), ('front', 'portrait')]
flower = sys.argv[1] == 'flower'
if flower:
    plan = [('main', 'photo')] * 2
# Shutter and ISO, None for Auto
hands = [(None, None), ('1/90', None), (None, 800), ('1/50', 400), ('0.5', None), ('1/10', None),
         ('1', 50), ('2', 50), ('10', 50)] if sys.argv[1] == 'hands' else []
if hands:
    plan = [('main', 'pro')] * len(hands)
near = [2, 8, None] if sys.argv[1] == 'near' else []
if near:
    plan = [('main', 'pro')] * 3
meters = [('spot', 3), ('matrix', 5), ('centre', 2)] if sys.argv[1] == 'meter' else []
if meters:
    plan = [('main', 'pro')] * 3
touches = sys.argv[1] == 'touch'
if touches:
    plan, lamp = [('main', 'photo')] * 2, Path('/sys/class/leds/white:torch/brightness')
locks = sys.argv[1] == 'lock'
if locks:
    plan, lamp = [('main', 'photo')] * 4, Path('/sys/class/leds/white:torch/brightness')
# Shutter and ISO by hand for each photo
apart = [(None, None)] * 4 + [('1/50', None), ('1/50', 400)] if sys.argv[1] == 'apart' else []
if apart:
    plan, lamp = [('main', 'pro')] * 6, Path('/sys/class/leds/white:torch/brightness')
heif = sys.argv[1] == 'heif'
if heif:
    plan = [('main', 'photo'), ('front', 'photo'), ('wide', None), ('main', 'hdr')]
auto = sys.argv[1] == 'auto'
if auto:
    plan = [('wide', None)] * 2 + [('main', 'photo')] * 2
palm, biased, tagged, moving, taking = (sys.argv[1] == name for name in ('palm', 'ev', 'place', 'gif', 'take'))
if moving or taking:
    plan, bursts = [('main', 'photo'), ('front', 'photo'), ('main', 'photo')], (0, 1)
if palm:
    plan = [('front', 'photo')] * 2
if biased:
    plan = [('main', 'photo')] * 3 + [('front', 'portrait')] * 2
if tagged:
    plan = [('main', 'photo')]
extra = sys.argv[1] == 'extra'
if extra:
    plan = [('front', 'photo')]
says = sys.argv[1] == 'voice'
if says:
    # Nothing is played aloud: the word is mixed into what the microphone hears, once the file 'say' is there.
    photo.voice.SOUND = 'sh', '-c', '"$@" | exec python3 -uc "$MIXER" "$*"', 'sh', *photo.voice.SOUND
    os.environ['MIXER'] = """import array, os, sys
word = open(os.environ['A52_PORTRAIT'], 'rb')
wide = 6 if '--channels=2' in sys.argv[1] else 1        # 48 kHz and two channels, or 16 kHz and one
while raw := sys.stdin.buffer.read(640 * wide):
    said = word.read(640) if os.path.exists(os.environ['XDG_RUNTIME_DIR'] + '/say') else b''
    said = [v for v in array.array('h', said.ljust(640, bytes(1))) for _ in range(wide)]
    sys.stdout.buffer.write(array.array('h', map(sum, zip(array.array('h', raw), said))).tobytes())"""
    plan = [('main', 'photo'), ('front', 'photo'), ('main', 'photo')]
hint = sys.argv[1] == 'hint'
if hint:
    plan = [('main', 'photo'), ('main', 'night')]
group = sys.argv[1] == 'group'
if group:
    plan = [('front', 'photo')] * 3

    class Two(socketserver.StreamRequestHandler):
        def handle(self):
            while head := self.rfile.read(52):
                _, frame, w, h, _, *sensor = struct.unpack('<4s3Ii2I24x', head)
                self.rfile.read(w * h)
                people = [(x, 100, x + 400, 500) for x in (300, 1500)]
                self.wfile.write(struct.pack('<4s3I496xI40i12B', b'A3D2', frame, 0, 1000, 2, *sum(people, ()), *[0] * 32, 90, 90, *[0] * 10))
                self.wfile.flush()

    detector = socketserver.ThreadingUnixStreamServer(str(tmp / 'a52-two-faces'), Two)
    detector.daemon_threads = True
    threading.Thread(target=detector.serve_forever, daemon=True).start()
    run = photo.photo_session.Session.run

    def seeing_two(self, *args):
        environment = self.core['environment']
        self.core = self.core | {'environment': lambda *a: (lambda env, *more: (env | {'LIBCAMERA_CAMSS_FACE_DETECT': str(tmp / 'a52-two-faces')}, *more))(*environment(*a))}
        run(self, *args)
    photo.photo_session.Session.run = seeing_two
# 0: off, 1: if it is dark, 2: always
lights = dict(flash=[0, 2, 1, 2, 2], selfie=[0, 2, 1, 0]).get(sys.argv[1], [])
selfie = sys.argv[1] == 'selfie'
if lights:
    plan = [('front', 'photo')] * 3 + [('front', 'night')] if selfie else [('main', 'photo')] * 3 + [('main', None), ('main', 'pro')]
    LED = Path('/sys/class/leds/white:torch')
index = {(lens, mode): i for i, (_, lens, mode) in enumerate(photo.CHOICES)}
photo.OPTIONS = tmp / 'a52-photo-test.json'
photo.OPTIONS.unlink(missing_ok=True)
photo.SPARE = 0     # the folder of the test is small
if heif:
    photo.OPTIONS.write_text('{"shape": "3:4", "timer": 0, "grid": false, "heif": true}')
if extra:
    photo.OPTIONS.write_text('{"shape": "3:4", "timer": 0, "grid": false, "floating": true, "at": [1, 0.5], "keep": true, "last": ["front", null],'
                             ' "kept": ["angle"], "wide": true, "filter": "%s"}' % photo.filters.names()[1])
app = photo.Photo()
app.options['group'] = not group
results, frames, started = [], [], [time.monotonic(), False]
shot = None
opened = 0
hold = [0]


shown, base, settled = [None], {}, [None]


def update(pixels, real=app.update):
    frames.append(time.monotonic())
    real(pixels)


def grey(texture):
    """24 x 32 fields of the upright picture, from 1440 x 1080 NV12"""
    load = photo.Gdk.TextureDownloader.new(texture)
    load.set_format(photo.Gdk.MemoryFormat.G8)
    data, stride = load.download_bytes()
    data = data.get_data()
    return [sum(data[(1057 - 45 * x + 11 * k) * stride + 45 * y + 22] for k in (0, 1, -1)) for y in range(32) for x in range(24)]


def green(texture):
    """How much of the picture the green edges are"""
    data, _ = photo.Gdk.TextureDownloader.new(texture).download_bytes()
    data = data.get_data()[::4 * 37], data.get_data()[1::4 * 37], data.get_data()[2::4 * 37]
    return sum(g > max(b, r) + 60 for b, g, r in zip(*data)) / len(data[0])


def upright():
    """Main is the sensor's picture turned clockwise, Front also a mirror: where its bright top left corner goes."""
    corner = bytes(255 * (x < 20 and y < 15) for y in range(30) for x in range(40))
    texture = photo.Gdk.MemoryTexture.new(40, 30, photo.Gdk.MemoryFormat.G8, photo.GLib.Bytes.new(corner), 40)
    for mirror, place in ((False, 7 * 30 + 22), (True, 32 * 30 + 22)):
        view, snapshot = photo.finder.Finder(mirror, (40, 30)), photo.Gtk.Snapshot()
        view.show(texture)
        view.snapshot(snapshot, 30, 40)
        load = photo.Gdk.TextureDownloader.new(app.window.get_renderer().render_texture(snapshot.to_node(), None))
        load.set_format(photo.Gdk.MemoryFormat.G8)
        data, stride = load.download_bytes()
        data = data.get_data()
        bright = [(x, y) for y in (7, 32) for x in (7, 22) if data[y * stride + x] > 128]
        assert bright == [(place % 30, place // 30)], (mirror, bright)


def saved(path):
    return list(subprocess.check_output(['ffmpeg', '-v', 'error', '-i', path, '-vf', 'scale=24:32:flags=area', '-pix_fmt', 'gray',
                                         '-f', 'rawvideo', '-'], timeout=20))


def drawn(size, top, height):
    """The viewfinder as drawn, 90 wide, but with this part of the sensor's picture"""
    view, snapshot = photo.finder.Finder(app.camera == 'front', size), photo.Gtk.Snapshot()
    view.top = top
    view.show(app.finder.texture, None, app.finder.upright)
    view.snapshot(snapshot, 90, height)
    load = photo.Gdk.TextureDownloader.new(app.window.get_renderer().render_texture(
        snapshot.to_node(), photo.finder.Graphene.Rect().init(0, 0, 90, height)))
    load.set_format(photo.Gdk.MemoryFormat.G8)
    data, stride = load.download_bytes()
    data = data.get_data()
    return [v for y in range(height) for v in data[y * stride:y * stride + 90]]


def colours(source):
    """The mean colour of the viewfinder or of a JPEG and how colourful it is, 0 to 255"""
    if isinstance(source, Path):
        data = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', source, '-vf', 'scale=24:32:flags=area', '-pix_fmt', 'rgb24',
                                        '-f', 'rawvideo', '-'], timeout=20)
        spots = [data[i:i + 3] for i in range(0, len(data), 3)]
    else:
        load = photo.Gdk.TextureDownloader.new(source)
        load.set_format(photo.Gdk.MemoryFormat.R8G8B8)
        data, stride = load.download_bytes()
        data = data.get_data()
        # Means of 8 x 8 against the noise
        spots = [[sum(data[(y + k) * stride + 3 * x + c:(y + k) * stride + 3 * x + 24 + c:3][i] for k in range(8) for i in range(8)) / 64
                  for c in range(3)] for y in range(22, 1058, 45) for x in range(22, 1418, 45)]
    return [sum(s[c] for s in spots) / len(spots) for c in range(3)], sum(max(s) - min(s) for s in spots) / len(spots)


def detail(path):
    """The edges of a JPEG in 24 x 32 fields"""
    return list(subprocess.check_output(['ffmpeg', '-v', 'error', '-i', path, '-vf', 'format=gray,sobel=scale=4,scale=24:32:flags=area',
                                         '-f', 'rawvideo', '-'], timeout=30))


def close(one, other):
    a, b = sum(one) / len(one), sum(other) / len(other)
    spread = (sum((p - a)**2 for p in one) * sum((q - b)**2 for q in other))**.5
    return sum((p - a) * (q - b) for p, q in zip(one, other)) / spread if spread else 0


def alike(whole, part, zoom):
    """Correlation of a zoomed picture with the middle of the whole one"""
    want = []
    for y in range(32):
        for x in range(24):
            u, v = (x - 11.5) / zoom + 11.5, (y - 15.5) / zoom + 15.5
            i, j = min(int(u), 22), min(int(v), 30)
            f, g = u - i, v - j
            want.append((whole[24*j+i] * (1-f) + whole[24*j+i+1] * f) * (1-g) + (whole[24*j+24+i] * (1-f) + whole[24*j+25+i] * f) * g)
    a, b = sum(want) / 768, sum(part) / 768
    spread = (sum((p - a)**2 for p in want) * sum((q - b)**2 for q in part))**.5
    return sum((p - a) * (q - b) for p, q in zip(want, part)) / spread if spread else 0


app.update = update
face = os.environ.get('A52_FACE')
face = Path(face).read_bytes() if face else None
took, changed, levels, before = [], [], [], [None, None]


def live(self, head, pixels, real=photo.portrait.Live.__call__):
    start = time.monotonic()
    before.append(face[:len(pixels)] if face else pixels)
    if face and self.fds:
        os.pwrite(self.fds[0], face[len(pixels):], 0)
    out = real(self, head, before[-1])
    took.append(time.monotonic() - start)
    # The filter is one picture late once it has started.
    self.seen = getattr(self, 'seen', 0) + 1
    changed.append(self.seen > 5 and not self.off and out not in before)
    levels.append(head[0 if len(head) == 1 else 4])
    del before[0]
    return out


photo.portrait.Live.__call__ = live


def lighted(self, on, *half, real=photo.Photo.light):
    base['white'] = base.get('white', False) or on
    real(self, on, *half)


photo.Photo.light = lighted


def drew(self, *args, real=photo.filters.Look.show):
    start = time.monotonic()
    out = real(self, *args)
    took.append(time.monotonic() - start)
    return out


photo.filters.Look.show = drew


def sitter(width, height, front):
    """The face as the sensor sees it, NV12"""
    return subprocess.check_output(
        ['ffmpeg', '-v', 'error', '-i', os.environ['A52_PORTRAIT'], '-frames:v', '1', '-vf',
         f'scale={height}:{width}:force_original_aspect_ratio=increase,crop={height}:{width},transpose={"clock" if front else "cclock"}',
         '-pix_fmt', 'nv12', '-f', 'rawvideo', '-'], timeout=30)


if near:
    def marked(self, *picture, real=photo.filters.Peaking.show):
        start = time.monotonic()
        texture = real(self, *picture)
        took.append(time.monotonic() - start)
        return texture

    photo.filters.Peaking.show = marked


if smooth:
    edited = []
    faces = {front: sitter(1440, 1080, front) for front in (True, False)}

    def engine(self, levels, pixels, real=photo.beauty.Live.__call__):
        start = time.monotonic()
        seen = faces[app.camera == 'front']
        out = real(self, levels, seen)
        took.append(time.monotonic() - start)
        if len(took) % 10 == 5:
            changed.append(not self.off and out[:len(seen)] != seen)
        return out

    def retouch(root, program, *args, real=photo.beauty.change):
        if root != photo.beauty.ROOT:
            return real(root, program, *args)
        fd, w, h, front = args[0][0], *args[1:4]
        seen = sitter(w, h, front)
        os.pwrite(fd, seen, 0)
        start = time.monotonic()
        real(root, program, *args)
        edited.append((args[5], args[-1], time.monotonic() - start, os.pread(fd, len(seen), 0) != seen))

    photo.beauty.Live.__call__, photo.beauty.change = engine, retouch


if codes or pages or scenes or flower or dish:
    code, search = sitter(1440, 1080, False), photo.finder.scan
    photo.finder.scan = lambda _pixels, width, height, _planes: search(code, width, height, (0, 1440, 1440 * 1080, 1440))
if tips:
    whole, corner, path = sitter(2160, 1620, False), [360, 270], []

    def turned(_pixels, width, height, _planes, real=photo.finder.scan):
        """The part that the camera sees after it has followed the disc for one more picture"""
        guide = app.tips
        for k, (move, size, room) in enumerate(zip(guide.move, (1440, 1080), (720, 540))):
            if guide.state in (photo.suggest.FOUND, photo.suggest.ON_THE_WAY, photo.suggest.STRAIGHT):
                corner[k] = max(0, min(room, corner[k] + max(-8, min(8, round(move / 2000 * size / 2) * 2))))
        left, top = corner
        path.append((time.monotonic(), guide.state, *guide.move, guide.angle))
        view = b''.join(whole[first + 2160 * row + left:first + 2160 * row + left + 1440] for first, start, rows in ((0, top, 1080), (2160 * 1620, top // 2, 540))
                        for row in range(start, start + rows))
        real(view, width, height, (0, 1440, 1440 * 1080, 1440))

    photo.finder.scan = turned
if palm:
    hand = sitter(1440, 1080, True)
    photo.finder.scan = lambda _pixels, width, height, _planes: app.palm.look(hand, width, height, (0, 1440, 1440 * 1080, 1440))


if dish:
    searched = []

    def search_dish(self, *args, real=photo.scene.Dish.read):
        start = time.monotonic()
        real(self, *args)
        searched.append(time.monotonic() - start)

    photo.scene.Dish.read = search_dish

if scenes:
    toned = []

    def finish(root, program, *args, real=photo.beauty.change):
        fd, w, h = args[0][0], *args[1:3]
        seen = sitter(w, h, False)
        os.pwrite(fd, seen, 0)
        start = time.monotonic()
        real(root, program, *args)
        step = time.monotonic() - start
        now = os.pread(fd, len(seen), 0)
        toned.append((args[3:], step, sum(abs(a - b) for a, b in zip(now[::9973], seen[::9973])) * 9973 / len(seen)))

    def lit(self, real=photo.scene.Tone.choice):
        self.shot.update(lux=300, gain=8, drc=1.5)      # a room by day, whatever it is now
        return real(self)

    photo.beauty.change, photo.scene.Tone.choice = finish, lit


if lights or flower or hands or meters or locks or apart:
    told, led = [], []

    def publish(self, raw, taken, request, real=photo.photo_session.Session.publish):
        told.append((taken.stdout, taken.stderr))
        if hands:       # how light the picture is
            light = os.pread(raw.fileno(), 4624 * 3468, 0)[::485]
            base['level'] = sum(light) / len(light)
        try:
            return real(self, raw, taken, request)
        except Exception as problem:
            print('camera: not saved,', repr(problem), *re.findall('(?:Photo type|(?:MFNR|HDR|Night) photo:) .*', taken.stderr)[:3])
            raise

    photo.photo_session.Session.publish = publish


if lights or locks:
    def spawn(*args, real=subprocess.Popen, **more):
        levels = (more.get('env') or {}).get('LIBCAMERA_LOG_LEVELS')
        if levels:
            more['env']['LIBCAMERA_LOG_LEVELS'] = levels.replace(',IPACamss:INFO', '') + ',IPACamss:DEBUG'
        return real(*args, **more)

    subprocess.Popen = spawn


if lights:
    def watch():
        while True:
            screen = int((photo.SCREEN / 'brightness').read_text()) if selfie and hasattr(app, 'white') and app.white.get_visible() else 0
            led.append((time.monotonic(), screen or int((LED / 'brightness').read_text()), int((LED / 'flash_strobe').read_text())))
            time.sleep(.004)

    threading.Thread(target=watch, daemon=True).start()


def paper(path, corners, real=photo.scan.Editor.open):
    """In place of Editor.open: the photo shows the sheet, too."""
    taken = path.read_bytes()
    assert path.name.startswith('.A52-scan-') and taken[2:4] == b'\xff\xe1' and off(corners) < .02, (path, corners)
    jpeg = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', os.environ['A52_PORTRAIT'], '-frames:v', '1', '-vf',
                                    'scale=3468:4624,transpose=cclock', '-q:v', '2', '-f', 'mjpeg', '-'], timeout=30)
    path.write_bytes(jpeg[:2] + taken[2:4 + int.from_bytes(taken[4:6])] + jpeg[2:])
    base['opened'] = time.monotonic()
    real(app.editor, path, corners)


def off(corners):
    return max(abs(a - b) for one, two in zip(corners, PAGE, strict=True) for a, b in zip(one, two))


def files():
    return {*folder.glob('*.jpg'), *folder.glob('*.heic'), *folder.glob('*.gif'), *folder.glob('*.mp4')}


def dark_rate():
    """In the dark the exposure is too long for more pictures."""
    if 'dark' in (app.session.note or ''):      # a burst, which has no single exposure
        return 0
    return .75e6 / app.session.details.get('exposure', 1)


def finish(new):
    global shot
    lens, mode = plan[len(results)]
    seconds = time.monotonic() - shot[0]
    late = [b - a for a, b in zip(frames, frames[1:]) if b > shot[0]]
    good = len(new) == 1
    size = f'nothing saved, {app.status.get_text()!r}'
    burst = len(results) in bursts and sorted(new)
    if burst and moving:
        size = subprocess.check_output(['ffprobe', '-v', 'error', '-count_frames', '-show_entries', 'stream=width,height,nb_read_frames',
                                        '-of', 'csv=p=0', burst[0]], text=True, timeout=12).strip()
        width, height, pictures = map(int, size.split(','))
        rate = sum(shot[0] - 1 < t <= shot[0] for t in frames)
        good = good and burst[0].suffix == '.gif' and (width, height) == (480, 640) and 9 <= pictures <= 12 and app.review.path == burst[0]
        size = f'GIF {size}, {burst[0].stat().st_size >> 10} KB, mean {sum(saved(burst[0])[:768]) / 768:.0f}, {rate} per s before'
    elif burst and taking:
        about = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-count_packets', '-show_streams', '-of', 'json', burst[0]], timeout=12))
        video, sound = about['streams']
        turn = next(d['rotation'] for d in video['side_data_list'] if 'rotation' in d)
        times = [float(t.strip(',')) for t in subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'v', '-show_entries', 'packet=pts_time',
                                                                       '-of', 'csv=p=0', burst[0]], text=True, timeout=12).split()]
        loud = subprocess.run(['ffmpeg', '-i', burst[0], '-vn', '-af', 'volumedetect', '-f', 'null', '-'], capture_output=True, text=True, timeout=12).stderr
        rate = sum(shot[0] - 1 < t <= shot[0] for t in frames)
        length, begin = float(video['duration']), float(sound['start_time'])     # the microphone needs a moment to open
        good = (good and (video['width'], video['height'], video['codec_name'], sound['codec_name'], sound['channels']) == (1440, 1080, 'h264', 'aac', 2)
                and turn == (-90 if lens == 'main' else 90) and 2 < length < 3.3 and begin < .4 and abs(begin + float(sound['duration']) - length) < .1
                and len(times) >= .85 * rate * length and 'max_volume: -91' not in loud and app.review.path == burst[0])
        size = (f'clip {length:.2f} s, sound {begin:.2f} to {begin + float(sound["duration"]):.2f} s, {len(times)} pictures, longest step {max(b - a for a, b in zip(times, times[1:])) * 1e3:.0f} ms, '
                f'turn {turn}, {int(video["bit_rate"]) / 1e6:.1f} Mbit/s, {rate} per s before, mean {sum(saved(burst[0])[:768]) / 768:.0f},{loud[loud.find("max_volume") + 11:][:9]}')
    elif burst:
        means = [sum(saved(f)) / 768 for f in burst]
        sizes = {subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'stream=width,height', '-of', 'csv=p=0', f],
                                         text=True, timeout=12).strip() for f in burst}
        dark = 'dark' in app.session.note
        # Every third frame: Front delivers 14 a second in a lit room, others 30.
        rate = sum(shot[0] - 1 < t <= shot[0] for t in frames)
        least = min(12 if looks else 14, int(rate * 2 / 3 * .9))
        good = (len(new) == app.session.count and [f.stem[-3:] for f in burst] == [f'-{n:02}' for n in range(1, len(new) + 1)] and
                max(means) - min(means) < 8 and (len(new) == 1 if dark else len(new) >= least) and
                sizes == {(SIZE[mode] if lens == 'main' else OTHER[lens])})
        size = f'burst of {len(new)}, {" ".join(sizes)}, level {min(means):.0f} to {max(means):.0f}'
    elif pages and len(results) == 1:
        good, size = not new and app.notice == 'No document saved', f'cancelled, scanned by itself after {base["opened"] - shot[0]:.1f} s'
    elif good:
        output, = new
        if output.suffix == '.heic':        # GdkPixbuf turns it upright
            from gi.repository import GdkPixbuf
            seen = GdkPixbuf.Pixbuf.new_from_file(str(output))
            size = f'{seen.get_height()},{seen.get_width()}'
        else:
            size = subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'stream=width,height',
                                            '-of', 'csv=p=0', output], text=True, timeout=12).strip()
        wide = app.window.measure(photo.Gtk.Orientation.HORIZONTAL, -1).minimum
        high = app.window.measure(photo.Gtk.Orientation.VERTICAL, app.window.get_width()).minimum
        assert not app.window.get_width() or wide <= app.window.get_width() and high <= app.window.get_height(), (wide, high)
        good = (output.suffix == '.heic') == (heif and mode != 'hdr') and size == (shapes[len(results)][2] if shapes else ('3264,2448', '4000,3000', '3264,2448')[len(results)] if group else '4000,3000' if extra or sys.argv[1] == 'front' and len(results) == 2 else FULL[lens] if full or lights and not mode else SIZE[mode] if lens == 'main' else OTHER[lens]) and output.stat().st_mode & 0o777 == 0o600
    if heif and good:
        size += f' {output.suffix}, {output.stat().st_size >> 10} KB'
    if auto and good:
        details = app.session.details
        kind, wanted = details['kind'], app.options['hdr']
        with open(output, 'rb') as file:
            assert struct.pack('<HHIH', 274, 3, 1, (6, 3, 8, 1)[len(results)]) in file.read(400), 'the photo lies wrong'
        good = (details['frames'] >= 6) == (kind in ('0x063', '0x0a2')) and (kind in ('0x063', '0x0a2')) in ((wanted, False) if lens == 'main' else (wanted,))
        size += f' Auto HDR {"on" if wanted else "off"}, kind {kind} of {details["frames"]} at lux {details["lux"]:.0f}, DRC {details["drc"]:.2f}, mean {sum(saved(output)) / 768:.0f}'
    if palm and good:
        good = bool(results) or 1.5 < shot[0] + seconds - base['waved'] and base['left'] == 2
        size += ' by the button' if results else f' by the palm, seen {base["waved"] - base["chosen"]:.2f} s after the choice'
    if biased and good:
        details = app.session.details
        shown[0] = 2.2 * math.log2(sum(saved(output)) / 768)
        if len(results) in (0, 3):
            base['ev'] = shown[0]
        good = (-1.6 < shown[0] - base['ev'] < -.4 if len(results) in (1, 4) else abs(shown[0] - base['ev']) < .3)
        size += f' at {app.sun.get_value():+g} EV, kind {details["kind"]} of {details["frames"]} at lux {details["lux"]:.0f}, DRC {details["drc"]:.2f}, {shown[0] - base["ev"]:+.2f} EV in the photo'
    if tagged and good:
        with open(output, 'rb') as file:
            head = file.read(4000)
        good = struct.pack('<HHI', 34853, 4, 1) in head
        size += f', location {"in" if good else "not in"} the photo, found {base["found"]:.0f} s after the choice'
        # White letters on what is below them
        rows = [subprocess.check_output(['ffmpeg', '-v', 'error', '-i', output, '-vf', f'crop=1000:270:200:{top},format=gray', '-f', 'rawvideo', '-'],
                                        timeout=20) for top in (210, 530)]
        white, below = (sum(v > 240 for v in row) / len(row) for row in rows)
        good = good and white > below + .02
        size += f', white {white:.0%} where the watermark is, {below:.0%} below it'
    if full:
        rate = sum(shot[0] - 1 < t <= shot[0] for t in frames)
        good = good and rate >= min(14, dark_rate()) and not app.session.fallback
        size += f', {rate} per s before' + (f', focus at {app.point}' if app.point else '')
    if looks and good:
        name, strength, left = looks[len(results)]
        rate = sum(shot[0] - 1 < t <= shot[0] for t in frames)
        (view, vivid), (still, bright) = shown[0], colours(min(new))
        if not results:
            base['colour'], base['still'] = (vivid, bright), still
        away = max(abs(a - b) for a, b in zip(view, still))
        # Front itself delivers 14.2 per second in a lit room.
        good = rate >= min(14 if lens == 'main' else 11, dark_rate()) and away < 15 and (left is None or all(abs(a - left * b) < 3 for a, b in zip((vivid, bright), base['colour'])))
        if name == 'Filter 1':
            good = good and max(abs(a - b) for a, b in zip(still, base['still'])) > 5
        size += (f' {name} {strength}, {rate} per s, colour {vivid:.1f} and {bright:.1f}, viewfinder {" ".join(f"{v:.0f}" for v in view)},'
                 f' photo {" ".join(f"{v:.0f}" for v in still)}')
        if took:
            size += f', {sorted(took)[len(took) // 2] * 1e3:.0f} ms each picture'
        took.clear()
    if smooth and good:
        rate = sum(shot[0] - 1 < t <= shot[0] for t in frames)
        want = smooth[len(results)] or 2 * (lens == 'front')
        good = rate >= min(14, dark_rate()) and bool(took) == bool(want) and all(changed) and [v[0] for v in edited] == [want] * bool(want) and all(v[3] for v in edited)
        size += f' smoothness {want}, {rate} per s'
        if want:
            size += f', {len(took)} pictures, {sorted(took)[len(took) // 2] * 1e3:.0f} ms each, photo at ISO {edited[0][1]} in {edited[0][2] * 1e3:.0f} ms' if edited else ', photo without it'
        for seen in took, changed, edited:
            seen.clear()
    if pages and not results:
        about = subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'stream=width,height:frame_tags=Orientation,Model:stream_side_data=rotation',
                                         '-of', 'csv=p=0', output], text=True, timeout=12).split()
        w, h = map(int, size.split(','))
        fields = saved(output)
        good = (len(new) == 1 and output.name.startswith('A52-scan-') and output.stat().st_mode & 0o777 == 0o600 and app.notice == 'Document saved'
                and 2000 < w < 3000 and 2600 < h < 3600 and min(fields[x] for x in range(24)) > 100)
        size += f' {about}, corners off by {base["off"]:.3f}, page seen {base["seen"]:.1f} s after the choice, editor {base["ready"]:.1f} s, saved {base["done"]:.1f} s'
        if 'words' in base:
            size += f', read in {base["reads"]:.1f} s: {base["words"]!r}'
    if (codes or pages) and good:
        rate = sum(shot[0] - 1 < t <= shot[0] for t in frames)
        good = rate >= min(14, dark_rate())
        size += f' code {"shown" if not results else "not shown"}, {rate} per s' if codes else f', {rate} per s'
    if scenes and good:
        rate = sum(shot[0] - 1 < t <= shot[0] for t in frames)
        kind = app.session.details['kind']
        want = kind in ('0x063', '0x0a2') or not results
        good = rate >= min(14, dark_rate()) and bool(shown[0]) == (mode != 'hdr') and len(toned) == bool(want) and all(row[0][2] == (shown[0] if not results else 0) and row[2] > .5 for row in toned)
        good = good and (mode != 'hdr' or bool(want))
        size += f' kind {kind} at lux {app.session.details["lux"]:.0f}, scene {shown[0]}, seen {base["seen"]:.1f} s after the choice, {rate} per s'
        for numbers, step, change in toned:
            size += f', finished in {step:.2f} s for {" ".join(f"{n:.4g}" for n in numbers)}, mean change {change:.1f}'
        toned.clear()
    if tips and good:
        rate = sum(shot[0] - 1 < t <= shot[0] for t in frames)
        if not results:
            seen = [row for row in path if base['chosen'] < row[0] < shot[0]]
            steps = [row for before, row in zip([(0, 0)] + seen, seen) if row[1] != before[1]]
            good = [row[1] for row in steps][:2] == [photo.suggest.LOOKING, photo.suggest.FOUND] and steps[-1][1] == photo.suggest.REACHED
            size += ', ' + ', '.join(f'state {state} after {at - base["chosen"]:.1f} s ({x:.0f} {y:.0f}, {angle:.0f} degrees)' for at, state, x, y, angle in steps)
        else:
            good = app.tips.state == 0 and not app.tips.wanted
        good = good and rate >= min(14, dark_rate())
        size += f', {rate} per s'
    if bits and good:
        good = (base['lamp'] == '8', base['lamp'] == '0' and list(base['seen']) == [3, 2, 1], base['lamp'] == '0' and base.get('white', False))[len(results)]
        size += f' lamp {base["lamp"]}, counted {list(base["seen"])}, white screen {base.get("white", False)}'
    if flower and good:
        shown[0] = sum(math.log2(float(x)) for x in re.findall('(?:ExposureTime|AnalogueGain|DigitalGain) = (\\S+)', told[-1][0]))
        base.setdefault('flower', shown[0])
        good = app.flower == (not results) and (not results or .3 < shown[0] - base['flower'] < .5)
        size += f' scene {app.scenes.scene} at lux {app.session.details["lux"]:.0f}, {shown[0]:.2f} EV' + f', {shown[0] - base["flower"]:+.2f} without the flower' * bool(results)
    if near and good:
        rate = sum(shot[0] - 1 < t <= shot[0] for t in frames)
        good = rate >= min(14, dark_rate()) and app.manual.focus == near[len(results)] and not isinstance(app.session.tables, photo.filters.Peaking)
        size += f' focus {app.manual.focus}, {rate} per s, {shown[0]:.2%} green'
        if took:
            size += f', {sorted(took)[len(took) // 2] * 1e3:.0f} ms each picture'
        took.clear()
    if touches and good:
        good = not app.spot
        if not results and base['went'] >= 4:       # by day the lamp is too weak to change the scene
            good = good and app.session.details['lux'] < 360
            size += f', INCONCLUSIVE: the touch went with the photo, the lamp is too weak at lux {app.session.details["lux"]:.0f}'
        else:
            size += f', the touch went {base["went"]:.2f} s after the lamp came on' if not results else ', the touch went with the photo'
    if locks and good:
        us, gain, digital = (float(re.search(name + ' = (\\S+)', told[-1][0])[1]) for name in ('ExposureTime', 'AnalogueGain', 'DigitalGain'))
        shown[0] = math.log2(us * gain * digital)
        tint = re.findall(r'Stock frame \d+: .* (wb \S+ cct \d+)', told[-1][1])[-1]
        first = base.setdefault('lock', (shown[0], tint))
        change, same = shown[0] - first[0], tint == first[1]
        good = (same and abs(change + (len(results) == 2)) < .05 and app.session.fixed and bool(app.spot) if len(results) < 3
                else not app.session.fixed and not app.spot and not same)
        size += f', locked after {base["fixed"]:.2f} s, {change:+.3f} EV against the first, {tint}'
    if apart and good:
        step = len(results)
        us, gain, digital = (float(re.search(name + ' = (\\S+)', told[-1][0])[1]) for name in ('ExposureTime', 'AnalogueGain', 'DigitalGain'))
        shown[0] = math.log2(us * gain * digital)
        ev = base.setdefault('apart', []) + [shown[0]]
        base['apart'] = ev
        middle = app.hits(app.spot, .5, .5, 3, 4)
        if not step:        # where the exposure goes next: to the part that differs most from the middle
            small = saved(min(new))
            parts = {((x + 1.5) / 24, (y + 1.5) / 32): sum(small[24 * (y + j) + x + i] for i in range(3) for j in range(3)) / 9
                     for x in range(1, 20) for y in range(1, 28) if abs(x - 10.5) > 3 or abs(y - 14.5) > 3}
            here = sum(small[24 * (15 + j) + 11 + i] for i in range(3) for j in range(3)) / 9
            base['there'] = max(parts, key=lambda p: abs(math.log2((parts[p] + 4) / (here + 4))))
            base['way'] = math.log2((parts[base['there']] + 4) / (here + 4))
        good = app.latched and app.session.fixed == (step < 5) and bool(app.metered) == (step == 1) and middle == (step != 2) and \
            (step == 0 or step == 5 or (ev[1] - ev[0]) * -base['way'] > .1 if step in (0, 1, 5) else abs(ev[2] - ev[1] - 1) < .15 if step == 2
             else abs(ev[step] - ev[0]) < (.3 if step == 3 else .5))
        size += f', {shown[0] - ev[0]:+.3f} EV against the first' + (f', the other place differs by {base["way"]:+.2f}' if step < 2 else '')
    if meters and good:
        way, word = meters[len(results)]
        rate = sum(shot[0] - 1 < t <= shot[0] for t in frames)
        with open(output, 'rb') as file:
            known = struct.pack('<HHII', 37383, 3, 1, word) in file.read(4000)
        us, gain, digital = (float(re.search(name + ' = (\\S+)', told[-1][0])[1]) for name in ('ExposureTime', 'AnalogueGain', 'DigitalGain'))
        shown[0] = math.log2(us * gain * digital)
        base.setdefault('meter', shown[0])
        good = rate >= min(14, dark_rate()) and known and app.session.metering == way
        size += f' {way}, {"" if known else "not "}in the photo, {rate} per s, {shown[0] - base["meter"]:+.2f} EV against the first'
    if hands and good:
        us, gain, digital = (float(re.search(name + ' = (\\S+)', told[-1][0])[1]) for name in ('ExposureTime', 'AnalogueGain', 'DigitalGain'))
        shown[0] = math.log2(us * gain * digital)
        base.setdefault('hands', shown[0])
        speed, iso = hands[len(results)]
        # A long photo has to keep the viewfinder waiting that long, and at the same ISO a longer one is lighter.
        good = max(late, default=0) >= (us / 1e6 if us > 4e5 else 0) and (len(results) < 7 or base['level'] > min(base['last'], 240)) \
            and (app.manual.shutter, app.manual.iso) == (speed, iso) and (not speed or abs(us - 1e6 * Fraction(speed)) <= max(10, us * (0 if iso else .0015))) \
            and (not iso or .95 < gain * digital / app.manual.gain < 1.15) and app.manual.kelvin == (5500 if len(results) == 3 else None) \
            and (bool(speed) == bool(iso) or abs(shown[0] - base['hands']) < .3 or not (gain * digital > 1.01 if speed and us > 30_000 else gain * digital < 100 if speed else us < 30_000))
        size += f' {us / 1e3:.2f} ms x {gain * digital:.1f}, level {base["level"]:.1f}, {shown[0] - base["hands"]:+.2f} EV against Auto'
        base['last'] = base['level']
        counted = list(base.pop('counted', {}))
        if speed and Fraction(speed) >= 1:
            good = good and counted[:1] == [int(speed)] and counted == sorted(counted, reverse=True) and counted[-1] <= 1
            size += f', counted {counted}'
        else:
            good = good and not counted
    if lights and good:
        want, fired = lights[len(results)], re.search('^Flash = 1$', told[-1][0], re.M) is not None
        torch, strobe = ([row for row in led if row[0] > shot[0] and row[i]] for i in (1, 2))
        small = saved(min(new))
        base.setdefault('dark', sum(small))
        good = (bool(torch) if mode == 'night' else not (fired or torch or strobe) if not want else torch and sum(small) > 1.5 * base['dark'] if selfie else
                (fired or want == 1) and fired == bool(strobe))
        size += f' flash {("off", "auto", "on")[want]}, {"fired" if fired else "not fired"}, level {sum(small) / 768:.1f}'
        print('along: ' + ' '.join(f'{sum(small[x::24]) / 32:.0f}' for x in range(24)), 'colour',
              ' '.join(f'{v:.0f}' for v in colours(min(new))[0]))
        print('camera:', ', '.join(re.findall('(?:ExposureTime|AnalogueGain|DigitalGain|ColourGains|ColourTemperature) = .*', told[-1][0])))
        steps, now, lens_way = [], None, []
        for line in told[-1][1].splitlines():
            state = re.search('Flash state (\\d+), .* share (\\S+)', line)
            frame = re.search(r'Stock frame \d+: lines (\d+) gain (\d+)\S+ wb (\S+) cct (\d+) .*settled (\d)', line)
            way = re.search(r'Stock AF \d+: position (\S+) .* status (\S+)', line)
            if way and now and now[0] == '3':
                lens_way.append('/'.join(way.groups()))
            if state:
                now = state.groups()
            elif frame and now:
                if not steps or steps[-1][0] != now[0]:
                    steps.append([now[0], 0])
                steps[-1][1:] = [steps[-1][1] + 1, *frame.groups(), now[1]]
            elif re.search('Flash: | flash ', line):
                print('says: ' + line[line.find('Camss'):][:220])
        if lens_way:
            print('lens:', *lens_way[::1 + len(lens_way) // 24])
        for step in steps:
            print('state:', *step)
        for name, rows in (('torch', torch), ('strobe', strobe)):
            if rows:
                print(f'{name}: {rows[0][0] - shot[0]:.2f} to {rows[-1][0] - shot[0]:.2f} s after the press, {len(rows)} looks, level {max(row[1] for row in rows)}')
        led.clear()
    if food and good:
        edges, (view, _), (still, _) = detail(min(new)), shown[0], colours(min(new))
        whole = base.setdefault(app.zoom_bar.zoom, edges)
        dish = app.dish
        ratio = []
        for far in (False, True):
            fields = [i for i in range(768) if (math.hypot((i // 24 + .5) / 32 - dish.middle[0], ((i % 24 + .5) / 24 - 1 + dish.middle[1]) * .75)
                                                > dish.size * .8 if far else
                                                math.hypot((i // 24 + .5) / 32 - dish.middle[0], ((i % 24 + .5) / 24 - 1 + dish.middle[1]) * .75)
                                                < dish.size * .3)]
            ratio.append(sum(edges[i] for i in fields) / max(1, sum(whole[i] for i in fields)))
        away = max(abs(a - b) for a, b in zip(view, still))
        good = away < 15 and app.session.details['kind'] not in ('0x063', '0x0a2') and (ratio[1] < .85 * ratio[0]) == dish.blur and app.session.details['zoom'] == (2 if len(results) > 2 else 1)
        size += (f' circle {dish.middle[0]:.2f} {dish.middle[1]:.2f} {dish.size:.2f}, blur {dish.blur}, warmth {dish.warmth}, edges {ratio[0]:.2f} in it, '
                 f'{ratio[1]:.2f} around, {app.zoom_bar.zoom}x, viewfinder {" ".join(f"{v:.0f}" for v in view)}, photo {" ".join(f"{v:.0f}" for v in still)}, '
                 f'{sorted(took)[len(took) // 2] * 1e3:.0f} ms each picture')
        took.clear()
    if zooms:
        of_lens = zooms[len(results)][0]
        rate = sum(shot[0] - 1 < t <= shot[0] for t in frames)
        view, still = shown[0], saved(output) if good else None
        if of_lens == 1:
            base[lens] = view, still
        same = [alike(a, b, of_lens) for a, b in zip(base[lens], (view, still or view))]
        far = [alike(a, b, 1) for a, b in zip(base[lens], (view, still or view))]
        good = good and app.zoom_bar.zoom == of_lens and rate >= min(14, dark_rate()) and (of_lens in (1, 10) or same[0] > far[0] and same[1] > far[1])
        size += f' at {of_lens}x, {rate} per s, like the middle {same[0]:.2f} and {same[1]:.2f}, like the whole {far[0]:.2f} and {far[1]:.2f}'
    if shapes and good:
        view, whole = shown[0]
        height = len(view) // 90
        still = list(subprocess.check_output(['ffmpeg', '-v', 'error', '-i', output, '-vf', f'scale=90:{height}:flags=area'
                                              + ',hflip' * (lens == 'front'), '-pix_fmt', 'gray', '-f', 'rawvideo', '-'], timeout=30))
        same, far = close(view, still), close(whole, still)
        waited = 2 if not results else 0
        good = same > .8 and (same > far or shapes[len(results)][0] == '3:4') and seconds > waited
        size += f' {shapes[len(results)][0]}, like the viewfinder {same:.3f}, like the whole picture {far:.3f}, timer {waited}'
    if mode == 'portrait' and lens == 'front':
        size += ' plain, ' + app.notice if app.session.plain else ' blurred'
    elif mode == 'portrait':
        good = good and not app.session.plain
        size += f' depth {app.session.details.get("depth")} ms away, sharp at {app.session.spot}'
    if mode == 'portrait':
        guide = app.guide.get_label()
        good = good and guide in photo.portrait.GUIDES.values() and (app.session.guide == 0 or not changed[-1])       # the words stay for a second
        depth = getattr(app.session, 'depth', None)
        size += f', says {guide}' + (f', depth camera {depth.level[0]} of 45 at {depth.lines} lines, gain {depth.gain}, lux {app.session.details["lux"]:.0f}' if depth else '')
        size += (f', {len(took)} preview pictures, {sum(changed)} with blur, {sorted(took)[len(took) // 2] * 1e3:.0f} ms each,'
                 f' longest {max(took) * 1e3:.0f} ms')
        # Whether the real room gives the rear blur enough to go by is not ours to say.
        good = good and not app.session.live.off and levels[-1] == 7 and \
            (bool(sum(changed)) == bool(face) or lens == 'main' and not face)
        took.clear()
        changed.clear()
    if new and app.session and app.session.note:
        size += ', ' + app.session.note
    way = 'preview kept running' if app.session and not app.session.fallback else 'camera restarted'
    print('PASS' if good else 'FAIL', lens, mode or 'native', size, f'{seconds:.1f} s, {way},',
          f'longest preview gap {max(late, default=0):.2f} s, opened {opened}x', flush=True)
    results.append(good)
    shot = None
    (tmp / 'say').unlink(missing_ok=True)


def touch(step):
    """Touch the brightest, then the darkest part, then that one again. Seconds of rest after each."""
    fields = grey(app.frame[1])
    if step:
        levels.append(sum(fields) / len(fields) / 3)
    if step < 2:
        inner = [24 * y + x for y in range(4, 28) for x in range(3, 21)]
        field[0] = (max if step == 0 else min)(inner, key=fields.__getitem__)
    if step < 3:
        w, h = app.preview.get_width(), app.preview.get_height()
        scale = min(w / 360, h / 480)
        app.aim(None, 1, w / 2 + (field[0] % 24 - 11.5) * 15 * scale, h / 2 + (field[0] // 24 - 15.5) * 15 * scale)
        assert bool(app.spot) == (step < 2)
        return True
    dark = levels[2] < 40
    good = dark or levels[1] > levels[0] * 1.03
    print('Too dark for' if dark else 'PASS' if good else 'FAIL', f'touch: mean level {levels[0]:.1f} by the brightest part, {levels[1]:.1f} by the darkest,'
          f' {levels[2]:.1f} without')
    results.append(good)


field, steps = [None], [0]


def alive():
    ticks, offer = [0], app.offer
    app.offer = lambda advice: (offer(advice), ticks.__setitem__(0, ticks[0] + 1))

    def front(now):
        app.window.is_active = lambda: now
        app.focus()
        return time.monotonic()

    def running(since):
        while app.mode != 'preview' or not app.fresh() or not app.shutter.get_sensitive():
            yield
        print(f'camera: runs {time.monotonic() - since:.1f} s after the app came in front')
        assert app.status.get_text() != 'Opening camera…' and not app.review.get_visible()

    front(False)
    since = time.monotonic()
    while time.monotonic() - since < 3:     # drawing the window for the first time takes one of them
        yield
    assert app.mode == 'idle' and ticks[0] > 15, f'{app.mode}, {ticks[0]} updates in 3 s'
    yield from running(front(True))
    stop = app.stop
    front(False)        # as when a menu opens
    front(True)
    since = time.monotonic()
    while time.monotonic() - since < 1:
        assert app.mode == 'preview' and app.stop is stop and not stop.is_set(), 'the camera restarts'
        yield
    front(False)
    while app.mode != 'stop':
        yield
    yield from running(front(True))
    front(False)
    while app.mode != 'stop':
        yield
    while app.mode != 'idle':
        yield
    since = time.monotonic()
    while time.monotonic() - since < 1:
        yield
    assert app.mode == 'idle' and app.status.get_text() == 'Camera off'
    yield from running(front(True))
    results.append(True)


def broken(kind, problem, trace):
    """GLib drops a timer whose function fails, and the app would stand still."""
    while trace.tb_next:
        trace = trace.tb_next
    print('FAIL', kind.__name__, problem, 'in', Path(trace.tb_frame.f_code.co_filename).name, 'line', trace.tb_lineno, flush=True)
    results.append(False)


sys.excepthook = broken


def drive():
    global shot, opened
    try:
        if time.monotonic() - started[0] > 100:
            raise TimeoutError(f'{app.mode}: {app.status.get_text()}')
        if not app.window or not app.window.get_mapped():
            return True
        if sys.argv[1] == 'live':
            started[1] = started[1] or alive()
            if next(started[1], 'end') == 'end':
                app.window.close()
                return False
            return True
        app.window.is_active = lambda: True
        if not started[1]:
            started[1] = True
            upright()
            app.shutter.connect('notify::sensitive', lambda *_: app.pulled and results.append(print('FAIL the shutter button loses the finger', flush=True)))
        if shot and pages and len(results) < 2 and app.editor.get_visible():
            if app.editor.sheet and app.editor.keys[0].get_sensitive():
                if 'reads' not in base:
                    base['ready'] = time.monotonic() - base['opened']
                base['off'], base['asked'] = off(app.editor.sheet.corners), time.monotonic()
                assert base['off'] < .02, app.editor.sheet.corners
                if not results and app.editor.reader.get_visible() and 'words' not in base:
                    if not app.editor.page.get_visible():
                        base['reads'] = time.monotonic()
                        app.editor.keys[2].emit('clicked')
                        return True
                    text = app.editor.words.get_buffer()
                    base['words'] = text.get_text(*text.get_bounds(), False)
                    base['reads'] = time.monotonic() - base['reads']
                    app.editor.keys[2].emit('clicked')
                    assert app.editor.text.get_text() == 'Text copied'
                app.editor.keys[len(results) == 0].emit('clicked')
            return True
        if hands and app.ends and app.finder.count:
            base.setdefault('counted', {})[app.finder.count] = True
        if shot:
            if says and len(results) < 2 and files() == shot[1] and time.monotonic() - shot[0] < 6:
                return True
            if 'asked' in base:
                base['done'] = time.monotonic() - base.pop('asked')
            if app.pulled and time.monotonic() - shot[0] > 2 + taking:
                app.let_go()
            if pages and len(results) == 1 and base['opened'] < shot[0] < time.monotonic() < shot[0] + 15:
                return True         # the app presses by itself
            if app.mode in ('idle', 'preview') and not app.timer and time.monotonic() - shot[0] > .3:
                finish(files() - shot[1])
                if len(results) == len(plan) and not zooms:
                    app.window.close()
                    return False
                hold[0] = time.monotonic()
            return True
        if len(results) == len(plan):
            if time.monotonic() - hold[0] > 2.5:
                hold[0] = time.monotonic()
                steps[0] += 1
                if not touch(steps[0] - 1):
                    app.window.close()
                    return False
            return True
        lens, mode = plan[len(results)]
        if zooms and app.mode == 'preview' and app.fresh() and settled[0] != len(results):
            # Press the button once, then let the picture settle.
            settled[0] = len(results)
            factor, key = zooms[len(results)]
            if key:
                app.zoom_bar.keys[photo.finder.ZOOMS.index(key)].emit('clicked')
            else:
                app.zoom_bar.set(factor)
            hold[0] = time.monotonic()
            return True
        if shapes and app.mode == 'preview' and app.fresh() and settled[0] != len(results) and \
                app.lens.get_selected() == index[lens, mode]:
            settled[0] = len(results)
            shape, key, _ = shapes[len(results)]
            app.option_keys['shape', shape].set_active(True)
            app.option_keys['timer', 0 if results else 2].set_active(True)
            app.option_keys['grid', True].set_active(True)
            if key is not None:
                app.zoom_bar.keys[key].emit('clicked')
            hold[0] = time.monotonic()
            return True
        if looks and app.mode == 'preview' and app.fresh() and settled[0] != len(results) and app.lens.get_selected() == index[lens, mode]:
            name, strength, _ = looks[len(results)]
            if sys.argv[1] == 'filter' and not results and 'listed' not in base:
                menu, small = app.menu.get_ancestor(photo.Gtk.Popover), {n: p.texture for n, p in getattr(app, 'tiny', {}).items() if p.texture}
                if 'opened' not in base:
                    menu.popup()
                    app.filter.get_first_child().set_active(True)
                    base['opened'] = time.monotonic()
                if {'None', 'Warm', 'Grayscale'} <= set(small):
                    tint = {}
                    for n in 'None', 'Warm', 'Grayscale':
                        raw = photo.Gdk.TextureDownloader.new(small[n]).download_bytes()[0].get_data()
                        tint[n] = sum(abs(raw[i] - raw[i + 2]) for i in range(0, len(raw), 4)) / 96 / 72
                    good = tint['Grayscale'] < 2 < abs(tint['Warm'] - tint['None']) + tint['None']
                    if good or 'seen' not in base:      # the first picture of a camera can be black
                        base['seen'] = time.monotonic() - base['opened']
                        print(f'camera: {len(small)} small pictures {base["seen"]:.2f} s after the list opened, level {sum(raw[::4]) / 96 / 72:.0f}, colour '
                              + ', '.join(f'{n} {v:.1f}' for n, v in tint.items()))
                    if not good:
                        assert time.monotonic() - base['opened'] < 4, tint
                        return True
                    base['listed'] = time.monotonic()
                    app.filter.get_first_child().set_active(False)
                    menu.popdown()
                assert time.monotonic() - base['opened'] < 8, ('no small pictures', app.samples.wanted, app.samples.busy, len(app.rows), app.mode)
                return True
            if name == 'Filter 1' and name not in photo.filters.names():
                if app.new_filter.get_sensitive():
                    base['asked'] = time.monotonic()
                    app.make_filter(os.environ['A52_PORTRAIT'])
                return True
            if 'asked' in base and name:
                print(f'camera: {app.notice} {time.monotonic() - base["asked"]:.1f} s after the choice')
                assert app.options['filter'] == name and app.no_filter.get_visible()
            elif 'asked' in base:
                app.title.set_text('Sea')
                app.title.emit('activate')
                assert app.options['filter'] == 'Sea' and 'Sea' in photo.filters.names() and app.notice is None, app.notice
                app.delete_filter('Sea')
                assert not app.options['filter'] and not app.no_filter.get_visible() and not app.title.get_visible() and not {'Filter 1', 'Sea'} & set(photo.filters.names())
            settled[0] = len(results)
            app.strong.set_value(strength)
            app.filter.set_selected(photo.filters.names().index(name) + 1 if name else 0)
            hold[0] = time.monotonic()
            return True
        if auto and app.mode == 'preview' and app.fresh() and settled[0] != len(results) and app.lens.get_selected() == index[lens, mode]:
            settled[0] = len(results)
            app.hold.turn = 90 * len(results)       # the phone on its side, on its head and on the other side
            app.option_keys['hdr', not len(results) % 2].set_active(True)
            hold[0] = time.monotonic()
            return True
        if (palm or biased or tagged or moving and not results) and app.mode == 'preview' and app.fresh() and settled[0] != len(results) and app.lens.get_selected() == index[lens, mode]:
            settled[0] = len(results)
            if palm:
                app.option_keys['palm', not results].set_active(True)
            elif moving:
                app.option_keys['pull', 'gif'].set_active(True)
            elif biased:
                assert not app.ev_bar.get_visible() and not app.sun.get_visible()
                app.option_keys['hdr', False].set_active(True)       # whether it is needed depends on the brightness
                app.aim(None, 1, app.preview.get_width() / 2, app.preview.get_height() / 2)
                app.place_sun()
                assert app.spot and app.sun.get_visible()
                app.sun.set_value(-1 if len(results) in (1, 4) else 0)
            else:
                app.option_keys['place', True].set_active(True)
                for option in ('marks', 1), ('marks', 2), ('marks', 4), ('date', 1), ('high', True), ('serif', True):
                    app.option_keys[option].set_active(True)
                app.words.set_text('Linux on the A52')
                assert app.session.mark == ('Linux on the A52', '%-d %b %Y %H:%M', 0, True, True) and app.words.get_sensitive()
            hold[0] = base['chosen'] = time.monotonic()
            return True
        if palm and not results and app.mode == 'preview' and 'chosen' in base:
            if app.timer:
                base['waved'], base['left'] = time.monotonic(), app.left
                shot = time.monotonic(), files()
            return True
        if tagged and app.mode == 'preview' and 'chosen' in base:
            if not app.where.now():
                return True
            base.setdefault('found', time.monotonic() - base['chosen'])
        if smooth and app.mode == 'preview' and app.fresh() and settled[0] != len(results) and app.lens.get_selected() == index[lens, mode]:
            settled[0] = len(results)
            app.show_options()
            assert [scale.get_value() for scale in app.faces] == [2 * (lens == 'front'), 0, 0, 0] and app.faces[0].get_sensitive()
            took.clear()                    # from the camera before
            if smooth[len(results)]:
                app.faces[0].set_value(smooth[len(results)])
            hold[0] = time.monotonic()
            return True
        if codes and app.mode == 'preview' and app.fresh() and settled[0] != len(results) and app.lens.get_selected() == index[lens, mode]:
            settled[0] = len(results)
            app.option_keys['codes', len(results) != 1].set_active(True)
            hold[0] = time.monotonic()
            return True
        if pages and app.mode == 'preview' and app.fresh() and settled[0] != len(results) and app.lens.get_selected() == index[lens, mode]:
            settled[0] = len(results)
            app.editor.open = paper
            app.option_keys['pages', (True, 'auto', False)[len(results)]].set_active(True)
            hold[0] = base['chosen'] = time.monotonic()
            return True
        if scenes and app.mode == 'preview' and app.fresh() and settled[0] != len(results) and app.lens.get_selected() == index[lens, mode]:
            settled[0] = len(results)
            app.option_keys['scenes', not results].set_active(True)
            hold[0] = base['chosen'] = time.monotonic()
            base['seen'] = 0
            return True
        if tips and app.mode == 'preview' and app.fresh() and settled[0] != len(results):
            settled[0] = len(results)
            app.option_keys['tips', not results].set_active(True)
            hold[0] = base['chosen'] = time.monotonic()
            return True
        if tips and not results and app.mode == 'preview' and app.tips.state != photo.suggest.REACHED:
            hold[0] = time.monotonic()
            return True
        if bits and app.mode == 'preview' and app.fresh() and settled[0] != len(results) and app.lens.get_selected() == index[lens, mode]:
            settled[0] = len(results)
            app.option_keys['flash', 2].set_active(True)
            if mode == 'photo':
                app.count(3)
            hold[0], base['seen'] = time.monotonic(), {}
            return True
        if bits and app.timer:
            base['seen'][app.finder.count] = app.finder.since
            if app.finder.count == 1 and time.monotonic() - app.finder.since > .5:
                app.cancel()
                assert not app.finder.count and app.mode == 'preview'
            hold[0] = time.monotonic()
            return True
        if flower and app.mode == 'preview' and app.fresh() and settled[0] != len(results):
            settled[0] = len(results)
            app.option_keys['scenes', not results].set_active(True)
            hold[0] = time.monotonic()
            return True
        if hands and app.mode == 'preview' and app.fresh() and settled[0] != len(results) and app.lens.get_selected() == index[lens, mode]:
            settled[0] = len(results)
            for values, value, (picker, _) in zip((photo.pro.SPEEDS, photo.pro.ISO), hands[len(results)], app.pickers):
                picker.set_selected(values.index(value) if value else len(values))
            app.pickers[2][0].set_selected(app.temps.index(5500 if len(results) == 3 else None))
            assert app.ev_bar.get_visible() == (None in hands[len(results)])
            hold[0] = time.monotonic()
            return True
        if meters and app.mode == 'preview' and app.fresh() and settled[0] != len(results) and app.lens.get_selected() == index[lens, mode]:
            settled[0], stream = len(results), app.stop
            app.show_options()
            assert app.option_keys['metering', 'spot'].get_sensitive()
            app.option_keys['metering', meters[len(results)][0]].set_active(True)
            assert app.mode == 'preview' and app.stop is stream, 'the camera starts again'
            hold[0] = time.monotonic()
            return True
        if touches and app.mode == 'preview' and app.fresh() and app.lens.get_selected() == index[lens, mode]:
            if settled[0] != len(results):
                settled[0], stream = len(results), app.stop
                app.sun.set_value(-1)
                assert app.manual.ev == -1
                app.aim(None, 1, app.preview.get_width() / 2, app.preview.get_height() / 2)
                assert app.spot and not app.manual and app.mode == 'preview' and app.stop is stream, 'the camera starts again'
                hold[0] = time.monotonic()
            state = 'changed' if app.session.moved else 'done' if app.session.steady else 'converging' if app.session.begun else 'none'
            if base.setdefault('states', [(0, '')])[-1][1] != state:
                base['states'].append((round(time.monotonic() - hold[0], 2), state))
            if time.monotonic() - hold[0] < 4.5:
                return True
            if not results and 'lamp' not in base:
                assert app.spot, 'the touch went by itself'
                lamp.write_text('60')
                base['lamp'] = time.monotonic()
            if not results and app.spot and time.monotonic() - base['lamp'] < 4:
                return True
            if not results and 'went' not in base:
                base['went'] = time.monotonic() - base['lamp']
                print(f'camera: touch {base["states"]}, lamp {lamp.read_text().strip()}', flush=True)
                lamp.write_text('0')
        if locks and app.mode == 'preview' and app.fresh() and app.lens.get_selected() == index[lens, mode]:
            if settled[0] != len(results):
                settled[0], stream = len(results), app.stop
                size = width, height = app.preview.get_width(), app.preview.get_height()
                if not results:
                    app.show_options()
                    app.option_keys['hdr', False].set_active(True)
                    lamp.write_text('8')        # in the dark the exposure stands at its limit
                    app.aim(photo.Gtk.GestureLongPress(), 1, width / 2, height / 2)
                    base['pressed'] = time.monotonic()
                elif len(results) == 1:
                    lamp.write_text('3')
                elif len(results) == 2:
                    app.sun.set_value(-1)
                else:
                    app.sun.set_value(0)
                    for zoom in 2, 1:
                        app.set_zoom(zoom)
                        assert app.session.fixed and app.spot, 'the zoom ends the lock'
                    scale = min(width / 360, height / 480)
                    left, above = app.finder.padlock(360 * scale, 480 * scale)
                    app.aim(None, 1, left + (width - 360 * scale) / 2, above + (height - 480 * scale) / 2)
                    assert not app.session.fixed and not app.spot, 'the padlock does nothing'
                assert app.mode == 'preview' and app.stop is stream, 'the camera starts again'
                hold[0] = time.monotonic()
            if app.session.fixed and 'fixed' not in base:
                base['fixed'] = time.monotonic() - base['pressed']
            if time.monotonic() - hold[0] < 4.5:
                return True
        if apart and app.mode == 'preview' and app.fresh() and app.lens.get_selected() == index[lens, mode]:
            step, width, height = len(results), app.preview.get_width(), app.preview.get_height()
            scale = min(width / 360, height / 480)

            def at(spot):
                return (spot[0] - .5) * 360 * scale + width / 2, (spot[1] - .5) * 480 * scale + height / 2

            def pull(start, end):
                (x, y), (u, v) = at(start), at(end)
                gesture = SimpleNamespace(get_start_point=lambda: (True, x, y), set_state=lambda _: None)
                app.grab(gesture, x, y)
                app.drag(gesture, u - x, v - y)
                app.drop(gesture, u - x, v - y)

            if settled[0] != step:
                settled[0], base['pressed'] = step, False
                lamp.write_text('8')        # in the dark the exposure stands at its limit
                app.bias.set_selected(photo.pro.EV.index(0))
                app.auto_focus.set_active(step != 3)
                for values, value, (picker, _) in zip((photo.pro.SPEEDS, photo.pro.ISO), apart[step], app.pickers):
                    picker.set_selected(values.index(value) if value else len(values))
                hold[0] = time.monotonic()
                return True
            if not base['pressed']:
                base['pressed'], stream = time.monotonic(), app.stop
                if step == 3:
                    app.near.set_value(2)
                if step in (1, 2):
                    pull((.5, .5), base['there'])       # first the exposure comes off, then the focus follows it
                else:
                    app.aim(photo.Gtk.GestureLongPress(), 1, *at((.5, .5)))
                assert app.mode == 'preview' and app.stop is stream, 'the camera starts again'
                hold[0] = time.monotonic()
            if app.session.fixed and time.monotonic() - base['pressed'] > 2:
                app.bias.set_selected(photo.pro.EV.index(step == 2))
                if step == 4:
                    lamp.write_text('3')
            if time.monotonic() - hold[0] < 5:
                return True
        if near and app.mode == 'preview' and app.fresh() and settled[0] != len(results) and app.lens.get_selected() == index[lens, mode]:
            settled[0], stream, value = len(results), app.stop, near[len(results)]
            if value:
                app.near.set_value(value)
                app.peak(True)
            else:
                app.auto_focus.set_active(True)
            assert app.mode == 'preview' and app.stop is stream and app.manual.focus == value, 'the camera starts again'
            assert isinstance(app.session.tables, photo.filters.Peaking) == bool(value)
            hold[0] = time.monotonic()
            return True
        if flower and app.mode == 'preview' and app.flower != (not results):
            hold[0] = time.monotonic()
            return True
        if scenes and not results and app.mode == 'preview' and not app.scenes.scene:
            return True
        if scenes and not results and app.mode == 'preview' and not base['seen']:
            base['seen'] = time.monotonic() - base['chosen']
        if pages and len(results) < 2 and app.mode == 'preview' and not app.scan_key.get_visible():
            base.pop('seen', None)
            return True
        if pages and app.mode == 'preview' and 'chosen' in base and 'seen' not in base:
            base['seen'] = time.monotonic() - base['chosen']
        if lights and app.mode == 'preview' and app.fresh() and settled[0] != len(results) and app.lens.get_selected() == index[lens, mode]:
            settled[0] = len(results)
            app.option_keys['flash', lights[len(results)]].set_active(True)
            hold[0] = time.monotonic()
            return True
        if dish and app.mode == 'preview' and app.fresh() and 'moved' not in base and app.lens.get_selected() == index[lens, mode]:
            if 'touched' not in base:
                app.dish.middle, app.dish.size, base['touched'] = TOUCH, .6, time.monotonic()
                app.show_food()
                app.session.focus(TOUCH)
                app.dishes.find(TOUCH)
            if app.dish.middle != TOUCH:
                base['moved'] = time.monotonic() - base['touched']
                (x, y), size = app.dish.middle, app.dish.size
                print(f'dish: circle at {x:.2f} {y:.2f}, {size:.2f} wide, {base["moved"]:.1f} s after the touch, search {sum(searched) * 1e3:.0f} ms')
                assert max(abs(a - b) for a, b in zip((x, y, size), DISH)) < .01
                hold[0] = time.monotonic()
            return True
        if food and app.mode == 'preview' and app.fresh() and settled[0] != len(results) and app.lens.get_selected() == index[lens, mode]:
            settled[0] = len(results)
            app.around.set_active(len(results) not in (0, 3))
            if len(results) == 3:
                app.zoom_bar.set(2)
            if len(results) == 2:
                w, h = app.preview.get_width(), app.preview.get_height()
                wide = min(w, h * 3 / 4)
                app.grab(None, w / 2, h / 2)
                app.drag(None, -.2 * wide, -.3 * wide)
                app.drop(None, -.2 * wide, -.3 * wide)
                assert abs(app.dish.middle[0] - .275) < .01 and abs(app.dish.middle[1] - .7) < .01, app.dish.middle
                edge = app.dish.size / 2 * wide * 4 / 3
                app.grab(None, w / 2 - .2 * wide + edge, h / 2 - .3 * wide)
                app.drag(None, -.25 * edge, 0)
                app.drop(None, -.25 * edge, 0)
                assert abs(app.dish.size - .3) < .01, app.dish.size
                app.warmth.set_value(8)
            hold[0] = time.monotonic()
            return True
        if group and app.mode == 'preview' and app.fresh() and app.camera == 'front':
            narrow = photo.photo_session.NARROW
            if settled[0] != len(results):
                settled[0] = len(results)
                if not results:
                    app.menu.get_ancestor(photo.Gtk.Popover).popup()
                elif len(results) == 1:
                    menu = app.menu.get_ancestor(photo.Gtk.Popover)
                    size, room = [(widget.get_width(), widget.get_height()) for widget in (menu, app.window)]
                    print('menu:', *size, 'window:', *room, 'all rows:', round(app.menu.get_vadjustment().get_upper()))
                    assert all(200 < a <= b for a, b in zip(size, room))
                    menu.popdown()
                    app.option_keys['group', True].set_active(True)
                else:
                    assert app.zoom_bar.zoom == 1
                    app.zoom_bar.set(narrow)
                hold[0] = time.monotonic()
                return True
            if not results and app.session.group is not True or len(results) == 1 and app.zoom_bar.zoom == narrow:
                hold[0] = time.monotonic()
                return True             # must not last
            assert app.zoom_bar.zoom == (1 if len(results) == 1 else narrow)
        # 1.5 s of unbroken preview since the button
        if (zooms or full or auto or moving or taking or palm or biased or group or flower or hands or near or meters or locks or apart or shapes or bursts or looks or food or dish or smooth or codes or pages or scenes or tips or bits or lights or says) and time.monotonic() - max([hold[0]] + frames[:1] + [b for a, b in zip(frames, frames[1:]) if b - a > .5]) < (4 if palm else 3 if full or biased else .3 if pages and len(results) == 1 else 1.5):
            return True
        if app.mode in ('idle', 'preview') and app.lens.get_selected() != index[lens, mode]:
            if lights and mode == 'pro':
                app.pickers[0][0].set_selected(len(photo.pro.SPEEDS))       # the flash needs automatic exposure
                app.pickers[2][0].set_selected(len(app.temps) - 1)          # and keeps a white balance set by hand
            if hint and results:
                if app.hint_key.get_visible():
                    assert app.hint_key.get_label() == 'Use Night mode' and app.options['nights']
                    app.hint_key.emit('clicked')
                    assert app.lens.get_selected() == index[lens, mode] and not app.options['nights']
            else:
                assert not extra, 'not in the last mode'
                app.lens.set_selected(index[lens, mode])
        elif app.mode == 'idle' and app.shutter.get_sensitive():
            assert opened < 20 and not app.status.get_text().startswith('Preview unavailable')
            opened += 1
            app.shutter.emit('clicked')
        elif app.mode == 'preview' and app.fresh() and app.shutter.get_sensitive():
            assert (app.camera, app.capture_mode) == (lens, mode)
            if sys.argv[1] == 'front' and len(results) == 2 and app.zoom_bar.zoom != 1:
                assert app.zoom_bar.zoom == photo.photo_session.NARROW and [key.get_visible() for key in app.zoom_bar.keys] == [1, 1, 0, 0, 0]
                app.zoom_bar.keys[0].emit('clicked')
                hold[0] = time.monotonic()
                return True
            if extra:
                assert opened <= 1      # never with another lens
                assert app.zoom_bar.zoom == 1 and app.options['wide'] and app.options['filter'] is None
                if 'angle' not in base:
                    base['angle'] = [(app.zoom_bar.set(zoom), json.loads(photo.OPTIONS.read_text())['wide'])[1] for zoom in (photo.photo_session.NARROW, 1)]
                    assert base['angle'] == [False, True], base['angle']
                    for name in photo.KEPT:
                        app.option_keys['kept', name].set_active(name != 'angle')
                    assert app.options['kept'] == ['filter', 'full']
                assert app.window.get_color().red > .9, 'a white window lights the face'
                key, held = app.floating, SimpleNamespace(get_start_point=lambda: (True, 10, 20), set_state=lambda state: None)
                corner = lambda: key.compute_point(app.window.get_child(), photo.Graphene.Point().init(0, 0))[1]
                if 'at' not in base:
                    assert key.get_visible() and key.get_sensitive()
                    base['at'] = corner().x, corner().y
                    key.drag(held, -5, 9)
                    assert not key.moving
                    key.drag(held, -100, -150)
                    hold[0] = time.monotonic()
                    return True
                if time.monotonic() - hold[0] < .5:
                    return True
                print(f'extra: {key.get_width()} x {key.get_height()} from {base["at"]} to {corner().x, corner().y} of {key.room()}, icon {key.get_icon_name()} '
                      f'{photo.Gtk.IconTheme.get_for_display(app.window.get_display()).has_icon(key.get_icon_name())}')
                assert max(abs(base['at'][0] - 100 - corner().x), abs(base['at'][1] - 150 - corner().y)) <= 1
            if codes and not results and not app.used[1]:
                assert app.code_bar.get_visible() and app.visit.get_visible() and app.code.get_text() == 'example.org/a52', \
                    (app.code_bar.get_visible(), app.visit.get_visible(), app.code.get_text(), vars(app.codes), len(code))
                app.code_bar.get_last_child().emit('clicked')
                assert app.window.get_clipboard().is_local() and app.content == app.link == 'https://example.org/a52'
                hold[0] = time.monotonic()
                return True
            assert not codes or not app.code_bar.get_visible()
            if full and len(results) == 1:
                w, h = app.preview.get_width(), app.preview.get_height()
                app.aim(None, 1, w / 2, h / 2)
                assert app.point == (.5, .5)
            if mode == 'portrait' and lens == 'main' and results and not shapes:
                w, h = app.preview.get_width(), app.preview.get_height()
                scale = min(w / 360, h / 480)
                if not app.latched:
                    app.aim(photo.Gtk.GestureLongPress(), 1, w / 2 + 36 * scale, h / 2 + 120 * scale)
                assert max(abs(app.session.spot[0] - .75), abs(app.session.spot[1] - .4)) < .001
                if not app.session.fixed:
                    return True
                assert app.preview.get_paintable() is app.finder and app.finder.lock and app.finder.size == (1440, 1080)
            if mode == 'portrait':
                app.blur.set_value(7)
            shown[0] = grey(app.frame[1]) if zooms else colours(app.frame[1]) if looks or food else app.scenes.scene if scenes else green(app.frame[1]) if near else None
            menu = app.option_keys['grid', True].get_parent().get_parent()
            places = [tuple(menu.query_child(widget))[:2] for widget in menu]
            assert len(set(places)) == len(places), 'two choices in one row of the menu'
            if shapes:
                print(f'level: line {app.finder.level.line}, disc {app.finder.level.disc}, sensor {app.finder.level.place}', flush=True)
                assert app.finder.level.place, 'the tilt sensor says nothing'
                height = round(90 * app.finder.size[0] / app.finder.size[1] / 2) * 2
                shown[0] = drawn(app.finder.size, app.finder.top, height), drawn((1440, 1080), 0, height)
            if says and app.options['voice'] == (len(results) == 2):
                app.option_keys['voice', len(results) < 2].set_active(True)
                hold[0] = time.monotonic()
                return True
            if says and len(results) < 2:
                assert app.voice.parts and all(part.poll() is None for part in app.voice.parts), 'nobody listens'
                if base.get('said') != len(results):
                    base['said'], shot = len(results), (time.monotonic(), files())
                    (tmp / 'say').touch()
                return True
            assert not says or not app.voice.parts, 'still listening'
            if bits:
                base['lamp'] = photo.LAMP.read_text().strip()
            shot = time.monotonic(), files()
            if len(results) in bursts and taking:
                app.film(SimpleNamespace(set_state=lambda state: None))
                assert app.pulled and app.mode == 'processing'
                if results:
                    app.pull(None, 0, -40)
                    app.let_go()
                    assert app.pulled and app.gif
                return True
            if len(results) in bursts:
                app.pull(SimpleNamespace(set_state=lambda state: None), 0, 90)
                assert app.pulled and app.mode == 'processing'
                return True
            if pages:
                assert app.scan_key.get_visible() == (len(results) < 2) == bool(app.finder.page)
            if not pages or len(results) != 1:      # that page is scanned without a touch
                (app.scan_key if pages and not results else app.floating if extra else app.shutter).emit('clicked')
            assert bool(app.timer) == (bool(shapes) and not results)
            if main and len(results) == len(plan) - 1:
                assert app.mode == 'processing'
                app.window.close()
                return False
    except Exception as exc:
        print('FAIL', type(exc).__name__, exc, 'in line', exc.__traceback__.tb_lineno, flush=True)
        app.quit()
        return False
    return True


with tempfile.TemporaryDirectory(dir=tmp) as work:
    folder = Path(work) / 'photos'
    folder.mkdir(mode=0o700)
    photo.pictures = photo.videos = lambda: folder
    photo.GLib.timeout_add(50, drive)
    app.run([])
    assert not app.awake, 'released after the end, this crashes'
    if shot:
        finish(files() - shot[1])
        print('closed right after the shutter')
if len(results) != len(plan) + bool(zooms) or not all(results):
    raise SystemExit('FAIL A52 Photo window')
print('PASS A52 Photo window', sys.argv[1])
