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


class Sheet(GObject.Object, Gdk.Paintable):
    """The photo with the corners of the page"""

    def __init__(self, picture, corners):
        super().__init__()
        self.corners, self.size = list(corners), (picture.get_width(), picture.get_height())
        self.texture = Gdk.MemoryTexture.new(*self.size, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(rgb(picture)), self.size[0] * 3)

    def do_get_intrinsic_width(self):
        return self.size[0]

    def do_get_intrinsic_height(self):
        return self.size[1]

    def do_get_intrinsic_aspect_ratio(self):
        return self.size[0] / self.size[1]

    def do_snapshot(self, snapshot, width, height):
        snapshot.append_texture(self.texture, Graphene.Rect().init(0, 0, width, height))
        finder.outline(snapshot, self.corners, width, height)
        colour = Gdk.RGBA()
        colour.parse('#ffd54a')
        for x, y in self.corners:
            mark = Gsk.RoundedRect()
            mark.init_from_rect(Graphene.Rect().init(x * width - 14, y * height - 14, 28, 28), 14)
            snapshot.append_border(mark, [4] * 4, [colour] * 4)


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
        self.view.add_controller(drag)
        self.words = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                  top_margin=12, bottom_margin=12, left_margin=12, right_margin=12)
        self.page = Gtk.ScrolledWindow(child=self.words, vexpand=True, visible=False)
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
        for widget in (self.view, self.page, self.text, self.reader, keys):
            self.append(widget)

    def place(self, x, y):
        width, height = self.view.get_width(), self.view.get_height()
        scale = min(width / self.sheet.size[0], height / self.sheet.size[1])
        return (x - width / 2) / scale / self.sheet.size[0] + .5, (y - height / 2) / scale / self.sheet.size[1] + .5

    def grab(self, _gesture, x, y):
        if self.sheet:
            x, y = self.place(x, y)
            self.held = min(range(4), key=lambda n: (self.sheet.corners[n][0] - x) ** 2 + (self.sheet.corners[n][1] - y) ** 2)
            self.start = self.sheet.corners[self.held]

    def drag(self, _gesture, x, y):
        if self.sheet:
            right, below = self.place(x, y)
            left, above = self.place(0, 0)
            self.sheet.corners[self.held] = (min(max(self.start[0] + right - left, 0), 1), min(max(self.start[1] + below - above, 0), 1))
            self.sheet.invalidate_contents()

    def open(self, photo, corners):
        """photo: a hidden file only for this, deleted at the end. corners: from the viewfinder, for a page that is not found again."""
        self.photo, self.sheet, self.saving = photo, None, False
        self.view.set_paintable(None)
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
        """The text of the page in place of the page, or the page again"""
        self.words.get_buffer().set_text(words or '')
        self.page.set_visible(bool(words))
        self.view.set_visible(not words)
        self.reader.set_label('Copy text' if words else 'Extract text')

    def read(self, *_):
        if self.page.get_visible():
            text = self.words.get_buffer()
            self.get_clipboard().set(text.get_text(*text.get_bounds(), False))
            self.text.set_text('Text copied')
        else:
            self.busy('Reading…')
            threading.Thread(target=self.extract, args=(self.photo, list(self.sheet.corners)), daemon=True).start()

    def extract(self, photo, corners):
        words = ''
        try:
            words = text_of(cut(self.scanner, photo, corners)).strip()
        except (OSError, ValueError, struct.error, subprocess.SubprocessError, GLib.Error) as error:
            print('scan:', error, file=sys.stderr, flush=True)
            self.scanner.close()
        GLib.idle_add(self.extracted, words)

    def extracted(self, words):
        self.show_words(words)
        self.ready('Touch and hold to select a part' if words else 'No text found')

    def cancel(self, *_):
        if self.page.get_visible():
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
        self.view.set_paintable(None)
        self.sheet = None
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


def text_of(page):
    """What it says, a line for each line. As on stock, the reader knows English, German, Polish and others, but not Czech."""
    asked = subprocess.run(beauty.sandbox(ROOT, '/h/ocr'), input=struct.pack('<2i', page.get_width(), page.get_height()) + rgb(page),
                           stdout=subprocess.PIPE, check=True, timeout=120)
    return asked.stdout.decode(errors='replace')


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
