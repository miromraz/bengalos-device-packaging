# SPDX-License-Identifier: GPL-3.0-or-later
"""
Documents, as in the stock camera app: a page in the viewfinder gets an outline and a Scan button, its corners can be
corrected in the photo, and then it is cut out and straightened. Its text can be read too. Samsung's own libraries do all
of it in a closed box.
"""
import math
from pathlib import Path
import struct
import subprocess
import sys
import threading
import time

import gi
gi.require_version('Gdk', '4.0')
gi.require_version('GdkPixbuf', '2.0')
gi.require_version('Graphene', '1.0')
gi.require_version('Gsk', '4.0')
gi.require_version('Gtk', '4.0')
from gi.repository import Gdk, GdkPixbuf, GLib, GObject, Graphene, Gsk, Gtk

import beauty
import finder

ROOT = Path.home() / '.local/lib/a52-docscan/root'
VIEW, PHOTO, STRAIGHTEN = range(3)      # what docscan.c is asked for
FOUND, MISSED = .3, 1          # seconds until the next look, which keeps a fast core busy for half a second
SIDE = 1440                             # enough of a photo to see its page and corners
STILL, STEADY = 2, 20           # seconds and pixels: how long the page has to stay in place to be scanned by itself
HINT = 'Drag the corners to adjust the scan area'
TOUCH = 'Touch a word, or drag over several'
WHOLE = [(.05, .05), (.95, .05), (.95, .95), (.05, .95)]


def rgb(picture):
    """The rows of a GdkPixbuf without gaps"""
    pixels, row, width = picture.get_pixels(), picture.get_rowstride(), picture.get_width() * 3
    return pixels if row == width else b''.join(pixels[n * row:n * row + width] for n in range(picture.get_height()))


class Scanner(beauty.Box):
    def __init__(self):
        super().__init__(ROOT, '/h/docscan')

    def look(self, what, width, height, picture, corners=((0, 0),) * 4):
        with self.lock:
            read = self.ask(struct.pack('<3i8f', what, width, height, *(v for corner in corners for v in corner)), picture)
            if what == STRAIGHTEN:
                width, height = struct.unpack('<2i', read(8))
                return width, height, read(width * height * 3)
            found, *flat = struct.unpack('<i8f', read(36))
            return list(zip(flat[::2], flat[1::2])) if found else None


class Reader:
    """look() gets every viewfinder picture. found(corners or None) is called from another thread while 'wanted' is set."""
    wanted = busy = off = False
    next = 0

    def __init__(self, found):
        self.scanner, self.found = Scanner(), found

    def look(self, pixels, width, height, planes):
        if self.wanted and not self.busy and not self.off and time.monotonic() >= self.next:
            self.busy = True
            threading.Thread(target=self.read, args=(pixels, width, height, planes), daemon=True).start()

    def read(self, pixels, width, height, planes):
        corners = None
        try:
            pixels = bytearray(beauty.tight(pixels, width, height, planes))
            size = width * height
            pixels[size::2], pixels[size + 1::2] = pixels[size + 1::2], pixels[size::2]     # Samsung's have red first
            corners = self.scanner.look(VIEW, width, height, pixels)
            if corners:     # upright, and again from the upper left
                corners = [(1 - y, x) for x, y in corners[3:] + corners[:3]]
        except (OSError, struct.error) as error:
            print('scan: viewfinder without it:', error, file=sys.stderr, flush=True)
            self.off = True
        finally:
            self.next = time.monotonic() + (FOUND if corners else MISSED)
            self.busy = False
            if self.wanted:
                self.found(corners)


class Steady:
    """Samsung's rule for a scan without a touch (AutoScanConditionChecker): the page is in the middle, large, and stays there."""
    start = None

    def __call__(self, corners, width, height):
        """None: no such page. False: it has to stay longer. True: scan it."""
        points, now = [(x * width, y * height) for x, y in corners or ()], time.monotonic()
        if not points:
            self.start = None
            return None
        (left, *_, right), (top, *_, bottom) = map(sorted, zip(*points))
        if not (left < width / 2 < right and top < height / 2 < bottom
                and (right - left > width / 2 or bottom - top > min(height, width * 4 / 3) / 2)
                and self.start and max(map(math.dist, self.start, points)) < STEADY):
            self.start, self.since = points, now
            return None
        if now - self.since < STILL:
            return False
        self.start = None
        return True


class Shown(GObject.Object, Gdk.Paintable):
    def __init__(self, picture):
        super().__init__()
        self.size = picture.get_width(), picture.get_height()
        self.texture = Gdk.MemoryTexture.new(*self.size, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(rgb(picture)), self.size[0] * 3)

    def do_get_intrinsic_width(self):
        return self.size[0]

    def do_get_intrinsic_height(self):
        return self.size[1]

    def do_get_intrinsic_aspect_ratio(self):
        return self.size[0] / self.size[1]

    def do_snapshot(self, *all):
        self.draw(*all)         # a do_snapshot of their own would be one for both classes


class Sheet(Shown):
    """The photo with the corners of the page"""

    def __init__(self, picture, corners):
        super().__init__(picture)
        self.corners = list(corners)

    def draw(self, snapshot, width, height):
        snapshot.append_texture(self.texture, Graphene.Rect().init(0, 0, width, height))
        finder.outline(snapshot, self.corners, width, height)
        colour = Gdk.RGBA()
        colour.parse('#ffd54a')
        for x, y in self.corners:
            mark = Gsk.RoundedRect()
            mark.init_from_rect(Graphene.Rect().init(x * width - 14, y * height - 14, 28, 28), 14)
            snapshot.append_border(mark, [4] * 4, [colour] * 4)


class Words(Shown):
    """
    The page with its text, as on stock: darker but for the words, and the chosen ones are blue.
    words: from words_of(). Places are 0 to 1 in the view, which shows more than the page's middle only without a pinch.
    """
    MOST = 8        # times larger

    def __init__(self, picture, words):
        super().__init__(picture)
        self.words, self.chosen, self.scale, self.corner = words, None, 1, (0, 0)

    def at(self, x, y):
        """The pixel of the page there"""
        return tuple((edge + place / self.scale) * size for edge, place, size in zip(self.corner, (x, y), self.size))

    def near(self, x, y, reach=math.inf):
        """The number of the next word, if it is not farther than so much of the view's width"""
        x, y = self.at(x, y)

        def away(n):
            left, top, right, bottom = self.words[n][:4]
            return math.hypot(max(left - x, 0, x - right), max(top - y, 0, y - bottom))
        n = min(range(len(self.words)), key=away)
        return n if away(n) <= reach * self.size[0] / self.scale else None

    def choose(self, one=None, other=None):
        self.chosen = None if one is None else (min(one, other), max(one, other))
        self.invalidate_contents()

    def zoom(self, scale, pixel, x, y):
        """So much larger, with this pixel there"""
        self.scale = min(max(scale, 1), self.MOST)
        self.corner = tuple(min(max(at / size - place / self.scale, 0), 1 - 1 / self.scale)
                            for at, size, place in zip(pixel, self.size, (x, y)))
        self.invalidate_contents()

    def text(self):
        """The chosen words, or all"""
        first, last = self.chosen or (0, len(self.words))
        return ''.join(gap + word for *_, gap, word in self.words[first:last + 1]).strip()

    def draw(self, snapshot, width, height):
        view, dark, blue = Graphene.Rect().init(0, 0, width, height), Gdk.RGBA(0, 0, 0, .25), Gdk.RGBA()
        blue.parse('#387aff66')
        across, down = (side * self.scale / size for side, size in zip((width, height), self.size))
        left, top = self.corner[0] * self.size[0], self.corner[1] * self.size[1]
        places = [Graphene.Rect().init((l - left) * across - 2, (t - top) * down - 2, (r - l) * across + 4, (b - t) * down + 4)
                  for l, t, r, b, *_ in self.words]
        snapshot.push_clip(view)
        snapshot.append_scaled_texture(self.texture, Gsk.ScalingFilter.TRILINEAR,
                                       Graphene.Rect().init(-left * across, -top * down, self.size[0] * across, self.size[1] * down))
        snapshot.push_mask(Gsk.MaskMode.INVERTED_ALPHA)
        for place in places:
            snapshot.append_color(Gdk.RGBA(0, 0, 0, 1), place)
        snapshot.pop()
        snapshot.append_color(dark, view)
        snapshot.pop()
        first, last = self.chosen or (0, -1)
        for n in range(first, last + 1):
            if n < last and self.words[n + 1][4] == ' ':        # up to the next word
                x, y = places[n].get_x(), places[n].get_y()
                places[n].init(x, y, max(places[n + 1].get_x() - x, 0), places[n].get_height())
            snapshot.append_color(blue, places[n])
        snapshot.pop()


class Editor(Gtk.Box):
    """
    Over the viewfinder after the photo for a scan. done(path) is called at the end, with None if there is no scan.
    """

    def __init__(self, scanner, done):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10, visible=False)
        self.add_css_class('background')
        self.scanner, self.done, self.sheet, self.photo, self.saving = scanner, done, None, None, False
        self.view = Gtk.Picture(vexpand=True, margin_top=20, margin_start=20, margin_end=20)
        drag = Gtk.GestureDrag()
        drag.connect('drag-begin', self.grab)
        drag.connect('drag-update', self.drag)
        pinch = Gtk.GestureZoom()
        pinch.connect('begin', lambda *_: self.pinch(drag, pinch))
        pinch.connect('scale-changed', lambda *_: self.larger(pinch))
        for gesture in drag, pinch:
            self.view.add_controller(gesture)
        self.words = None
        self.text = Gtk.Label(label=HINT)
        self.reader = Gtk.Button(label='Extract text', halign=Gtk.Align.CENTER, visible=(ROOT / 'h/ocr').is_file())
        self.reader.set_size_request(140, 48)
        self.reader.connect('clicked', self.read)
        keys = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER, margin_bottom=20)
        self.keys = []
        for label, call in (('Cancel', self.cancel), ('Save scan', self.save)):
            key = Gtk.Button(label=label)
            key.set_size_request(140, 48)
            key.connect('clicked', call)
            keys.append(key)
            self.keys.append(key)
        self.keys[-1].add_css_class('suggested-action')
        self.keys.append(self.reader)
        for widget in (self.view, self.text, self.reader, keys):
            self.append(widget)

    def place(self, x, y):
        width, height = self.view.get_width(), self.view.get_height()
        across, down = (self.words or self.sheet).size
        scale = min(width / across, height / down)
        return (x - width / 2) / scale / across + .5, (y - height / 2) / scale / down + .5

    def grab(self, _gesture, x, y):
        if self.words:
            word, self.before, self.touched = self.words.near(*self.place(x, y), .06), self.words.chosen, (x, y)
            first, last = self.before or (None, None)
            self.held = last if word == first else first if word == last else word       # an end moves, the other stays
            self.choose(word, self.held)
        elif self.sheet:
            x, y = self.place(x, y)
            self.held = min(range(4), key=lambda n: (self.sheet.corners[n][0] - x) ** 2 + (self.sheet.corners[n][1] - y) ** 2)
            self.start = self.sheet.corners[self.held]

    def drag(self, _gesture, x, y):
        if self.words:
            if self.held is not None:
                self.choose(self.words.near(*self.place(self.touched[0] + x, self.touched[1] + y)), self.held)
        elif self.sheet:
            right, below = self.place(x, y)
            left, above = self.place(0, 0)
            self.sheet.corners[self.held] = (min(max(self.start[0] + right - left, 0), 1), min(max(self.start[1] + below - above, 0), 1))
            self.sheet.invalidate_contents()

    def choose(self, *words):
        self.words.choose(*words)
        self.reader.set_label('Copy' if self.words.chosen else 'Copy all')
        self.text.set_text(TOUCH)

    def pinch(self, drag, pinch):
        """Two fingers on the words: what the first one chose was not meant."""
        if self.words:
            drag.set_state(Gtk.EventSequenceState.DENIED)
            self.held = None
            self.choose(*self.before or ())
            _, x, y = pinch.get_bounding_box_center()
            self.pinned = self.words.scale, self.words.at(*self.place(x, y))

    def larger(self, pinch):
        if self.words:
            _, x, y = pinch.get_bounding_box_center()
            self.words.zoom(self.pinned[0] * pinch.get_scale_delta(), self.pinned[1], *self.place(x, y))

    def open(self, photo, corners):
        """photo: a hidden file only for this, deleted at the end. corners: from the viewfinder, for a page that is not found again."""
        self.photo, self.sheet, self.saving = photo, None, False
        self.show_words(None)
        self.set_visible(True)
        self.busy('Looking for the page…')
        threading.Thread(target=self.load, args=(photo, corners), daemon=True).start()

    def busy(self, text):
        self.text.set_text(text)
        for key in self.keys:
            key.set_sensitive(False)

    def load(self, photo, corners):
        sheet = None
        try:
            whole = GdkPixbuf.Pixbuf.new_from_file(str(photo)).apply_embedded_orientation()
            width, height = whole.get_width(), whole.get_height()
            scale = SIDE / max(width, height, SIDE)
            small = whole.scale_simple(round(width * scale), round(height * scale), GdkPixbuf.InterpType.BILINEAR)
            try:
                corners = self.scanner.look(PHOTO, small.get_width(), small.get_height(), rgb(small)) or corners
            except (OSError, struct.error):
                self.scanner.close()
            sheet = Sheet(small, corners or WHOLE)
        except GLib.Error as error:
            print('scan:', error.message, file=sys.stderr, flush=True)
        GLib.idle_add(self.show, sheet)

    def show(self, sheet):
        if not sheet:
            self.finish(None)
            return
        self.sheet = sheet
        self.view.set_paintable(sheet)
        self.ready(HINT)

    def ready(self, text):
        self.text.set_text(text)
        for key in self.keys:
            key.set_sensitive(True)

    def show_words(self, words):
        """The page with its text in place of the photo, or the photo again"""
        self.words = words
        self.view.set_paintable(words or self.sheet)
        self.reader.set_label('Copy all' if words else 'Extract text')

    def read(self, *_):
        if self.words:
            self.get_clipboard().set(self.words.text())
            self.text.set_text('Text copied')
        else:
            self.busy('Reading…')
            threading.Thread(target=self.extract, args=(self.photo, list(self.sheet.corners)), daemon=True).start()

    def extract(self, photo, corners):
        words = None
        try:
            page = cut(self.scanner, photo, corners)
            found = words_of(page)
            words = Words(page, found) if found else None
        except (OSError, ValueError, struct.error, subprocess.SubprocessError, GLib.Error) as error:
            print('scan:', error, file=sys.stderr, flush=True)
            self.scanner.close()
        GLib.idle_add(self.extracted, words)

    def extracted(self, words):
        self.show_words(words)
        self.ready(TOUCH if words else 'No text found')

    def cancel(self, *_):
        if self.words:
            self.show_words(None)
            self.text.set_text(HINT)
        else:
            self.finish(None)

    def save(self, *_):
        self.busy('Saving…')
        self.saving = True
        threading.Thread(target=self.write, args=(self.photo, list(self.sheet.corners))).start()      # not a daemon: the app waits for it

    def write(self, photo, corners):
        output = photo.with_name(photo.name.removeprefix('.'))
        try:
            straighten(self.scanner, photo, corners, output)
        except (OSError, ValueError, struct.error, GLib.Error) as error:
            print('scan:', error, file=sys.stderr, flush=True)
            self.scanner.close()
            GLib.idle_add(self.failed)
            return
        photo.unlink(missing_ok=True)
        GLib.idle_add(self.finish, output)

    def failed(self):
        """The photo and the corners stay for another try."""
        self.saving = False
        self.ready('Could not save. Check the corners and the free space.')

    def leave(self):
        """The app closes: without a decision there is no scan."""
        if self.photo and not self.saving:
            self.photo.unlink(missing_ok=True)

    def finish(self, output):
        self.set_visible(False)
        self.sheet = None
        self.show_words(None)
        self.photo.unlink(missing_ok=True)
        self.photo = None
        self.done(output)


def turned(corners, turn):
    """The corners in the picture turned right by so many degrees, from the new top left one on"""
    for _ in range(turn // 90):
        corners = [(1 - y, x) for x, y in (*corners[3:], *corners[:3])]
    return corners


def cut(scanner, photo, corners):
    """The page between these corners, straightened, as large as in the photo"""
    whole = GdkPixbuf.Pixbuf.new_from_file(str(photo)).apply_embedded_orientation()
    width, height, pixels = scanner.look(STRAIGHTEN, whole.get_width(), whole.get_height(), rgb(whole), corners)
    if not width:
        raise ValueError('no page between these corners')
    return GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes(pixels), GdkPixbuf.Colorspace.RGB, False, 8, width, height, width * 3)


def words_of(page):
    """
    (left, top, right, bottom, what is before it, word) for each. As on stock, the reader knows English, German, Polish and
    others, but not Czech.
    """
    asked = subprocess.run(beauty.sandbox(ROOT, '/h/ocr', 'places'), input=struct.pack('<2i', page.get_width(), page.get_height()) + rgb(page),
                           stdout=subprocess.PIPE, check=True, timeout=120)
    words, gap = [], ''
    for line in asked.stdout.decode(errors='replace').split('\n'):
        for word in line.split('\t') if line else ():
            *place, text = word.split(',', 4)
            words.append((*map(int, place), gap, text))
            gap = ' '
        gap = '\n' if line else '\n\n'
    return words


def straighten(scanner, photo, corners, output):
    """Writes the page between these corners with the photo's details."""
    page = cut(scanner, photo, corners)
    part = output.with_name(output.name + '.part')
    good, jpeg = page.save_to_bufferv('jpeg', ['quality'], ['100'])
    if not good:
        raise ValueError('no JPEG')
    try:
        part.write_bytes(jpeg[:2] + upright(photo) + jpeg[2:])
        part.rename(output)
    finally:
        part.unlink(missing_ok=True)


def upright(photo):
    """The Exif part of our own photo, for a picture that needs no turning"""
    with open(photo, 'rb') as file:
        if file.read(4) != b'\xff\xd8\xff\xe1':
            return b''
        size = file.read(2)
        body = bytearray(file.read(int.from_bytes(size) - 2))
    at = body.find(struct.pack('<HHI', 274, 3, 1))
    if at >= 0:
        body[at + 8:at + 10] = struct.pack('<H', 1)
    return b'\xff\xe1' + size + body
