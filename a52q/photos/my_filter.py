# SPDX-License-Identifier: GPL-3.0-or-later
"""A filter with the colours of a picture, like "My Filters" of the stock camera. Its own library does it in a closed box."""
from pathlib import Path
import re
import subprocess

import gi
gi.require_version('GdkPixbuf', '2.0')
gi.require_version('Gtk', '4.0')
from gi.repository import GdkPixbuf, GLib, Gtk

import beauty
import filters
import scan

ROOT = Path.home() / '.local/lib/a52-my-filter/root'
SIDE, TABLE = 256, 512
SMALLEST, LONGEST = 300, 2.66       # the stock app refuses other pictures


def check(picture):
    """Width and height. ValueError says what is wrong with the picture."""
    form, width, height = GdkPixbuf.Pixbuf.get_file_info(str(picture))
    if not form:
        raise ValueError('Not a picture')
    if min(width, height) < SMALLEST:
        raise ValueError('Picture too small for a filter')
    if max(width, height) / min(width, height) >= LONGEST:
        raise ValueError('Picture too long for a filter')
    return width, height


class Cut(Gtk.Window):
    """
    Which part of the picture gives its colours. done(part) gets that as left, top, right and bottom, 0 to 1.
    One finger pulls a corner or an edge, or moves the frame from its middle.
    """
    NEAR = 32       # units from an edge

    def __init__(self, parent, picture, done):
        super().__init__(transient_for=parent, modal=True, title='Choose part', default_width=340, default_height=520)
        whole = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(picture), 1280, 1280, True).apply_embedded_orientation()
        longer, shorter = sorted(check(picture), reverse=True)
        sides = (longer, shorter) if whole.get_width() > whole.get_height() else (shorter, longer)
        self.least = [SMALLEST / side for side in sides]
        self.part = [0, 0, 1, 1]
        self.sheet = scan.Sheet(whole, ())
        self.lay()
        self.view = Gtk.Picture(paintable=self.sheet, vexpand=True, margin_top=20, margin_bottom=20, margin_start=20, margin_end=20)
        drag = Gtk.GestureDrag()
        drag.connect('drag-begin', lambda _, x, y: self.grab(x, y))
        drag.connect('drag-update', lambda _, x, y: self.pull(x, y))
        self.view.add_controller(drag)
        bar = Gtk.HeaderBar(show_title_buttons=False)
        for label, put, act in (('Cancel', bar.pack_start, lambda: None), ('Make filter', bar.pack_end, lambda: done(self.part))):
            key = Gtk.Button(label=label)
            key.connect('clicked', lambda _, act=act: (self.destroy(), act()))
            put(key)
        key.add_css_class('suggested-action')
        self.set_titlebar(bar)
        self.set_child(self.view)

    def shown(self):
        """Width and height of the picture in the window"""
        sides, room = self.sheet.size, (self.view.get_width(), self.view.get_height())
        scale = min(have / side for have, side in zip(room, sides))
        return [(side * scale, (have - side * scale) / 2) for have, side in zip(room, sides)]

    def grab(self, *at):
        self.before, self.held = self.part[:], [False] * 4
        for way, (place, (side, free)) in enumerate(zip(at, self.shown())):
            away = [abs(place - free - edge * side) for edge in self.part[way::2]]
            if min(away) < self.NEAR:
                self.held[way + 2 * (away[1] < away[0])] = True
        if not any(self.held):
            self.held = [True] * 4

    def pull(self, *by):
        for way, (pulled, (side, _)) in enumerate(zip(by, self.shown())):
            (low, high), least, (first, last) = self.before[way::2], self.least[way], self.held[way::2]
            pulled /= side
            if first and last:
                pulled = max(-low, min(1 - high, pulled))
                self.part[way::2] = low + pulled, high + pulled
            elif first:
                self.part[way] = max(0, min(high - least, low + pulled))
            elif last:
                self.part[way + 2] = min(1, max(low + least, high + pulled))
        self.lay()

    def lay(self):
        left, top, right, bottom = self.part
        self.sheet.corners = [(left, top), (right, top), (right, bottom), (left, bottom)]
        self.sheet.invalidate_contents()


def make(picture, part=(0, 0, 1, 1)):
    """The name of the new filter"""
    check(picture)
    if tuple(part) == (0, 0, 1, 1):
        small = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(picture), SIDE, SIDE, False)
    else:
        whole = GdkPixbuf.Pixbuf.new_from_file(str(picture)).apply_embedded_orientation()
        left, top, right, bottom = (round(edge * side) for edge, side in zip(part, (whole.get_width(), whole.get_height()) * 2))
        small = whole.new_subpixbuf(left, top, right - left, bottom - top).scale_simple(SIDE, SIDE, GdkPixbuf.InterpType.BILINEAR)
    flat = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, SIDE, SIDE)
    flat.fill(0xffffffff)
    small.composite(flat, 0, 0, SIDE, SIDE, 0, 0, 1, 1, GdkPixbuf.InterpType.NEAREST, 255)
    table = subprocess.run(beauty.sandbox(ROOT, '/h/myfilter', '/h/MyFilterModel.tflite'), input=flat.get_pixels(),
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=60).stdout
    if len(table) != TABLE * TABLE * 3:
        raise OSError('no table of colours')
    numbers = [int(name[7:]) for name in filters.names() if re.fullmatch(r'Filter \d+', name)]
    name = f'Filter {max(numbers, default=0) + 1}'
    filters.OWN.mkdir(parents=True, exist_ok=True)
    part = filters.OWN / '.new'
    GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes(table), GdkPixbuf.Colorspace.RGB, False, 8, TABLE, TABLE, TABLE * 3).savev(str(part), 'png')
    part.rename(filters.file(name))
    return name
