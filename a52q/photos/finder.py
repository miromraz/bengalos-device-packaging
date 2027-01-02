# SPDX-License-Identifier: GPL-3.0-or-later
"""The viewfinder in the window: the camera's own buffers, turned upright by the graphics chip, focus mark and zoom keys."""
import fcntl
import mmap
import os
import struct
import subprocess
import time

import gi
gi.require_version('Gdk', '4.0')
gi.require_version('Gsk', '4.0')
gi.require_version('Gtk', '4.0')
from gi.repository import Gdk, GLib, GObject, Graphene, Gsk, Gtk, Pango, PangoCairo

import camera_view
from camera_view import HEAD

SYNC = 0x40086200       # DMA_BUF_IOCTL_SYNC
NV12 = 0x3231564e       # DRM format
ZOOMS = (.5, 1, 2, 4, 10)
scan = None             # gets each picture before it goes on: qr.Reader.look


def torch(lamp, on):
    """Switches the lamp. While it is on, a helper waits for the app's end and then switches it off, also after a crash."""
    if on:
        torch.helper = subprocess.Popen(['sh', '-c', 'read -r _ || echo 0 > "$0"', lamp], stdin=subprocess.PIPE)
    lamp.write_text('8' if on else '0')
    if not on and torch.helper:
        torch.helper.communicate(b'\n')
        torch.helper = None


torch.helper = None


def camera_colours():
    """What the camera delivers: BT.601, full range"""
    colours = Gdk.CicpParams()
    colours.set_color_primaries(1)
    colours.set_transfer_function(13)
    colours.set_matrix_coefficients(6)
    colours.set_range(Gdk.CicpRange.FULL)
    return colours.build_color_state()


def read(fd, height, planes):
    """The bytes of a picture of the camera"""
    size = planes[2] + planes[3] * height // 2
    fcntl.ioctl(fd, SYNC, struct.pack('=Q', 1))         # start reading
    with mmap.mmap(fd, size, prot=mmap.PROT_READ) as pixels:
        copy = pixels[:]
    fcntl.ioctl(fd, SYNC, struct.pack('=Q', 5))         # end
    return copy


def picture(channel, data, fd, tables=None):
    """
    A texture of a picture that the camera lends. The graphics driver wants rows of a multiple of 64 bytes and the
    camera has 1440, so this copies once. The buffer goes back at once. tables: Pro's tone for brightness and colour, or
    a filter.
    """
    number, width, height, *planes, camera_view.moment = HEAD.unpack(data)
    try:
        copy = read(fd, height, planes)
    finally:
        os.close(fd)
        channel.send(b'\0' + number.to_bytes(4, 'little'))
    if scan:
        scan(copy, width, height, planes)
    if hasattr(tables, 'show'):
        return tables.show(copy, width, height, planes)
    if tables:
        copy = copy[:planes[2]].translate(tables[0]) + copy[planes[2]:].translate(tables[1])
    make = Gdk.MemoryTextureBuilder()
    make.set_bytes(GLib.Bytes.new(copy))
    make.set_width(width)
    make.set_height(height)
    make.set_format(Gdk.MemoryFormat.G8_B8R8_420)
    make.set_color_state(camera_colours())
    for plane in (0, 1):
        make.set_offset(plane, planes[2 * plane])
        make.set_stride_for_plane(plane, planes[2 * plane + 1])
    return make.build()


def direct(picture):
    """A texture of a camera_view.Picture without a copy. The widths of video are multiples of 64."""
    width, height, *planes = picture.places
    make = Gdk.DmabufTextureBuilder()
    make.set_display(Gdk.Display.get_default())
    make.set_width(width)
    make.set_height(height)
    make.set_fourcc(NV12)
    make.set_modifier(0)
    make.set_n_planes(2)
    make.set_color_state(camera_colours())
    for plane in (0, 1):
        make.set_fd(plane, picture.fd)
        make.set_offset(plane, planes[2 * plane])
        make.set_stride(plane, planes[2 * plane + 1])
    return make.build(None, None)


# The scale of Samsung's camera: marks 7 units apart, this many from one key to the next. A key's mark holds the finger for 10 units.
MARK, GAPS, STICKY, STAYS = 7, (8, 8, 8, 10), 10, 5


class ZoomBar(Gtk.Box):
    """
    Keys from 0.5x to 10x, counted from the main camera, where Ultra-wide is 0.5. Two fingers on the picture zoom too.
    change(zoom) is of the lens in use, swap(zoom) of the other one, when a key needs that.
    A finger that moves along the keys, or rests on them, gets a scale instead. It leaves five seconds after the finger.
    """

    def __init__(self, change, swap):
        super().__init__(halign=Gtk.Align.CENTER, visible=False)
        self.add_css_class('linked')
        self.zoom, self.lens, self.wanted = 1, None, None
        self.fixed = False      # a recording keeps its lens
        self.steps = ZOOMS
        self.change, self.swap = change, swap
        self.keys = []
        for place, factor in enumerate(ZOOMS):
            key = Gtk.ToggleButton(label=f'{factor:g}×')
            key.set_size_request(52, 40)
            key.connect('clicked', self.press, place)
            self.keys.append(key)
            self.append(key)
        self.dial, self.leaves = None, 0        # the place on the scale that is in the middle
        drag = Gtk.GestureDrag(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        hold = Gtk.GestureLongPress(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        drag.connect('drag-begin', self.grab)
        drag.connect('drag-update', self.pull)
        drag.connect('drag-end', lambda drag, x, y: (self.pull(drag, x, y), self.let_go()))      # the last way has no update of its own
        hold.connect('pressed', lambda *_: self.open(drag))
        self.add_controller(drag)
        self.add_controller(hold)
        hold.group(drag)

    def shown(self):
        return self.zoom / (2 if self.lens == 'wide' else 1)

    def place(self, shown):
        """Where a zoom is on the scale"""
        return sum(max(0, min(1, (shown - low) / (high - low))) * gaps * MARK for low, high, gaps in zip(self.steps, self.steps[1:], GAPS))

    def at(self, place):
        """The zoom at a place on the scale"""
        for low, high, gaps in zip(self.steps, self.steps[1:], GAPS):
            if place <= gaps * MARK:
                return low + (high - low) * place / gaps / MARK
            place -= gaps * MARK
        return high

    def grab(self, *_):
        self.start = self.before = self.place(self.shown())
        self.stuck = None
        if self.leaves:
            GLib.source_remove(self.leaves)
            self.leaves = 0

    def open(self, drag):
        if self.slides():
            drag.set_state(Gtk.EventSequenceState.CLAIMED)      # no key hears of it
            if self.dial is None:
                self.dial = self.start
                for key in self.keys:
                    key.set_can_target(False)
                self.queue_draw()

    def let_go(self, *_):
        if self.dial is not None:
            self.dial = self.place(self.shown())
            self.queue_draw()
            self.leaves = GLib.timeout_add_seconds(STAYS, self.close)

    def close(self):
        if self.leaves:
            GLib.source_remove(self.leaves)
        self.dial, self.leaves = None, 0
        for key in self.keys:
            key.set_can_target(True)
        self.mark()
        self.queue_draw()

    def pull(self, drag, x, y):
        if self.dial is None and max(abs(x), abs(y)) < 5 or self.start is None:
            return
        self.open(drag)
        if self.dial is None:
            return
        place, one, wide = self.start - x, self.place(1), self.lens == 'wide'
        if self.stuck is None:
            passed = [mark for mark in map(self.place, self.steps) if min(self.before, place) < mark < max(self.before, place)]
            self.stuck = min(passed, key=lambda mark: abs(mark - self.before), default=None)
        if self.stuck is not None:
            if abs(place - self.stuck) <= STICKY:
                place = self.stuck
            else:
                off = STICKY if place > self.stuck else -STICKY
                self.start, place, self.stuck = self.start - off, place - off, None
        self.before = place
        both = self.lens in ('main', 'wide') and self.keys[0].get_visible() and not self.fixed
        self.dial = max(0 if both or wide else one, min(self.place(5 if wide else 10), place))
        self.queue_draw()
        if both and (self.dial <= 0 and not wide or self.shown() < 1):       # as on stock nothing happens on the way from .5x to 1x
            if self.dial >= one or not wide:
                self.start = None
                self.soon(lambda: self.press(None, self.steps.index(1) if wide else 0))
        else:
            zoom = max(1, self.at(self.dial) * (2 if wide else 1))
            self.soon(lambda: self.set(zoom))

    def do_snapshot(self, snapshot):
        if self.dial is None:
            Gtk.Box.do_snapshot(self, snapshot)
            return
        w, h = self.get_width(), self.get_height()
        back = Gsk.RoundedRect()
        back.init_from_rect(Graphene.Rect().init(0, 0, w, h), h / 2)
        snapshot.push_rounded_clip(back)

        def paint(tint, *area):
            colour = Gdk.RGBA()
            colour.parse(tint)
            snapshot.append_color(colour, Graphene.Rect().init(*area))

        paint('rgba(0,0,0,.6)', 0, 0, w, h)
        keys = [round(self.place(step)) for step in self.steps]
        for mark in range(0, keys[-1] + 1, MARK):
            away = mark - self.dial
            tall = 12 if mark in keys else 7
            paint(f'rgba(255,255,255,{max(0, 1 - 2 * abs(away) / w) * (1 if mark in keys else .6):.2f})', w / 2 + away - 1, h - 5 - tall, 2, tall)
        paint('#ffd54a', w / 2 - 1.5, h - 21, 3, 16)
        text = self.create_pango_layout(f'{self.shown():.1f}×')
        snapshot.translate(Graphene.Point().init((w - text.get_pixel_size().width) / 2, 1))
        white = Gdk.RGBA()
        white.parse('white')
        snapshot.append_layout(text, white)
        snapshot.pop()

    def set(self, zoom):
        self.zoom = min(max(zoom, 1), 10)
        if self.dial is not None and len(self.steps) < 3:       # another mode, without a scale
            self.close()
        elif self.dial is None:     # another text moves the keys, and with them where a finger is
            self.mark()
        elif self.leaves:
            self.dial = self.place(self.shown())
            self.queue_draw()
        self.change(self.zoom)

    def mark(self):
        shown = self.shown()
        here = max((f for f in self.steps if f <= shown + .001), default=self.steps[0])
        for key, factor in zip(self.keys, self.steps):
            key.set_active(factor == here)
            key.set_label(f'{shown if factor == here else factor:.1f}'.removesuffix('.0') + '×')

    def press(self, _key, place):
        factor = self.steps[place]
        if self.lens == ('main' if factor < 1 else 'wide') and not self.fixed:
            self.swap(max(factor, 1))
        else:
            self.set(factor * (2 if self.lens == 'wide' else 1))

    def slides(self):
        """Not with only the two angles of a Front portrait"""
        return self.get_visible() and self.get_sensitive() and len(self.steps) > 2

    def step(self, way):
        """.1x up or down. Between .5x and 1x is only the change of the lens. Both as on stock."""
        if not self.slides():
            return
        if self.lens == 'wide' and way > 0 and not self.fixed:
            self.press(None, self.steps.index(1))
        elif self.lens == 'main' and way < 0 and self.zoom == 1 and self.keys[0].get_visible():
            self.press(None, 0)
        else:
            self.set((round(self.zoom * 100) + 10 * way) // 10 / 10)

    def pinch(self, picture, *touches):
        """Two fingers on this widget. They are none of these gestures of one finger."""
        fingers = Gtk.GestureZoom()
        fingers.connect('begin', lambda *_: (setattr(self, 'start', self.zoom),
                                             [touch.set_state(Gtk.EventSequenceState.DENIED) for touch in touches]))
        fingers.connect('scale-changed', self.follow)
        picture.add_controller(fingers)

    def follow(self, _fingers, scale):
        self.soon(lambda zoom=self.start * scale: self.set(zoom))

    def soon(self, act):
        """Fingers move faster than the camera answers: only the newest place counts, once all that is waiting was read."""
        if not self.wanted:
            GLib.idle_add(self.reach)
        self.wanted = act

    def reach(self):
        act, self.wanted = self.wanted, None
        if self.slides():
            act()


class Modes(Gtk.ScrolledWindow):
    """The row of modes of Samsung's camera. pick(name) is called for a touch. The last key stands for all the others, and shows the one in use."""

    def __init__(self, pick, names, name):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.EXTERNAL, vscrollbar_policy=Gtk.PolicyType.NEVER)
        self.pick, self.name = pick, name
        self.get_hadjustment().connect('changed', lambda _: self.centre())
        self.fill(names)

    def fill(self, names):
        self.names, row = [*names, 'More'], Gtk.Box(halign=Gtk.Align.CENTER, spacing=4)
        self.keys = [Gtk.ToggleButton(label=label, has_frame=False) for label in self.names]
        for key, label in zip(self.keys, self.names):
            key.connect('clicked', lambda _, label=label: (self.set(self.name), self.pick(label)))      # only a change of the mode moves the mark
            row.append(key)
        self.set_child(row)
        self.set(self.name)

    def set(self, name):
        self.name = name
        for key, label in zip(self.keys, self.names):
            key.set_active(label == name or label == 'More' and name not in self.names)
        self.keys[-1].set_label('More' if name in self.names else name)
        self.centre()

    def centre(self):
        """The mode in use, when the row is wider than the window"""
        key, way = self.keys[self.place()], self.get_hadjustment()
        found, where = key.compute_bounds(key.get_parent())
        if found:
            way.set_value(where.get_x() + where.get_width() / 2 - way.get_page_size() / 2)

    def place(self):
        return self.names.index(self.name if self.name in self.names else 'More')

    def next(self, way):
        """A swipe to the left is 1, to the right -1."""
        if 0 <= self.place() + way < len(self.names):
            self.pick(self.names[self.place() + way])


class Order(Gtk.Window):
    """A list whose rows one finger moves. done(names) gets them in their new order."""

    def __init__(self, parent, title, names, done, note=''):
        super().__init__(transient_for=parent, modal=True, title=title, default_width=300)
        self.names, self.held = list(names), None
        self.rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, homogeneous=True)
        for name in self.names:
            self.rows.append(Gtk.Label(label=name, height_request=36))
        drag = Gtk.GestureDrag()
        drag.connect('drag-begin', lambda _, x, y: self.grab(y))
        drag.connect('drag-update', lambda drag, x, y: self.move(drag.get_start_point()[2] + y))
        for end in 'drag-end', 'cancel':
            drag.connect(end, lambda *_: self.grab(None))
        self.rows.add_controller(drag)
        bar = Gtk.HeaderBar(show_title_buttons=False)
        for label, put, act in (('Cancel', bar.pack_start, lambda: None), ('Done', bar.pack_end, lambda: done(self.names))):
            key = Gtk.Button(label=label)
            key.connect('clicked', lambda _, act=act: (self.destroy(), act()))
            put(key)
        key.add_css_class('suggested-action')
        self.set_titlebar(bar)
        whole = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=8, margin_bottom=8, margin_start=12, margin_end=12)
        whole.append(Gtk.Label(label=note, wrap=True, justify=Gtk.Justification.CENTER, visible=bool(note)))
        # A finger on the rows moves one, so only the bar at the side scrolls a list that is too long.
        whole.append(Gtk.ScrolledWindow(child=self.rows, hscrollbar_policy=Gtk.PolicyType.NEVER, kinetic_scrolling=False,
                                        propagate_natural_height=True, max_content_height=600, vexpand=True))
        self.set_child(whole)

    def row(self, place):
        return list(self.rows)[place]

    def at(self, y):
        return max(0, min(len(self.names) - 1, int(y * len(self.names) // self.rows.get_height())))

    def grab(self, y):
        if self.held is not None:
            self.row(self.held).remove_css_class('held')
        self.held = None if y is None else self.at(y)
        if y is not None:
            self.row(self.held).add_css_class('held')

    def move(self, y):
        place = self.at(y)
        if self.held in (None, place):
            return
        row = self.row(self.held)
        self.names.insert(place, self.names.pop(self.held))
        self.rows.reorder_child_after(row, self.row(place if place > self.held else place - 1) if place else None)
        self.held = place


def held(widget, change):
    """change(True) when a finger has been on the widget for .2 s, change(False) when it leaves. One that is switched off does not hear that."""
    timers = []

    def begin():
        timers.clear()
        if widget.is_sensitive():
            change(True)

    def heard(finger, _):
        kind = finger.get_current_event().get_event_type()      # the signal's own event comes out as None
        if kind in (Gdk.EventType.TOUCH_BEGIN, Gdk.EventType.BUTTON_PRESS) and not timers:
            timers.append(GLib.timeout_add(200, begin))
        elif kind in (Gdk.EventType.TOUCH_END, Gdk.EventType.TOUCH_CANCEL, Gdk.EventType.BUTTON_RELEASE):
            if timers:
                GLib.source_remove(timers.pop())
            change(False)

    finger = Gtk.EventControllerLegacy(propagation_phase=Gtk.PropagationPhase.CAPTURE)
    finger.connect('event', heard)
    widget.add_controller(finger)


def outline(snapshot, corners, width, height):
    """Lines between the corners of a page, 0 to 1 of the width and the height"""
    path = Gsk.PathBuilder()
    for n, (x, y) in enumerate(corners):
        (path.line_to if n else path.move_to)(x * width, y * height)
    path.close()
    colour = Gdk.RGBA()
    colour.parse('#ffd54a')
    snapshot.append_stroke(path.to_path(), Gsk.Stroke.new(3), colour)


LOCK = 24       # units, as on stock


class Finder(GObject.Object, Gdk.Paintable):
    """
    Upright picture. Front is mirrored. 'spot' is the touched point, 0 to 1 from the top left.
    size: the part of the sensor's picture that counts, in the middle and from row 'top' on. grid: lines at the thirds.
    level: draws the level that comes with them.
    circle: the sharp part of Food, middle and diameter in units of the width. page: the corners of a document.
    guide: draws where the panorama goes. lock: a padlock above the touched point, True: closed, None: none.
    light: a circle with a sun, where the exposure is measured. tips: shot suggestions, which take the level's place.
    count: the seconds until the photo, shown from 'since' on and upright for a phone turned by 'turn'.
    """
    top, grid, level, circle, page, guide, lock, tips = 0, False, None, None, None, None, None, None
    count = since = turn = 0

    def __init__(self, mirror=False, size=(1440, 1080)):
        super().__init__()
        self.texture = self.spot = self.light = None
        self.mirror, self.size = mirror, size

    def show(self, texture, owner=None, upright=False):
        """upright: it is not turned like the sensor's own, but shows as much."""
        self.texture, self.owner, self.upright = texture, owner, upright
        self.invalidate_contents()

    def touch(self, widget, x, y):
        """
        A touch on the widget that shows this: the point in the sensor's picture, None if it takes back the last one,
        False beside the picture.
        """
        rows, columns = self.size
        w, h = widget.get_width(), widget.get_height()
        scale = min(w / columns, h / rows)
        x, y = (x - w / 2) / scale / columns + .5, (y - h / 2) / scale / rows + .5
        if not (0 <= x < 1 and 0 <= y < 1):
            return False
        again = self.spot and max(abs(self.spot[0] - x), abs(self.spot[1] - y) * rows / columns) < 1 / 16
        self.spot = None if again else (x, y)
        self.invalidate_contents()
        return None if again else (1 - y, 1 - x) if self.mirror else (y, 1 - x)

    def padlock(self, width, height):
        """The middle of the padlock in a picture of this size. It stays inside."""
        return self.spot[0] * width, max(self.spot[1] * height - width / 16 - LOCK / 2, LOCK / 2)

    def number(self, snapshot, width):
        """The countdown. Size, place and movement are those of Samsung's camera."""
        since = time.monotonic() - self.since
        text = Pango.Layout.new(PangoCairo.FontMap.get_default().create_context())
        font = Pango.FontDescription('Sans Bold')
        font.set_absolute_size(69 * Pango.SCALE)
        text.set_font_description(font)
        text.set_text(str(self.count))
        ink, _ = text.get_pixel_extents()
        size = 1 - (1 - min(1, since / .4)) ** 4.7
        snapshot.save()
        snapshot.translate(Graphene.Point().init(width / 2, 30 + 38))
        snapshot.rotate(-self.turn)
        snapshot.scale(size, size)
        snapshot.push_opacity(max(0, min(1, (1 - since) / .2)))
        for away, tint in ((1, 'rgba(0,0,0,.3)'), (0, '#fcfcfc')):
            colour = Gdk.RGBA()
            colour.parse(tint)
            snapshot.save()
            snapshot.translate(Graphene.Point().init(away - ink.x - ink.width / 2, away - ink.y - ink.height / 2))
            snapshot.append_layout(text, colour)
            snapshot.restore()
        snapshot.pop()
        snapshot.restore()

    def do_get_intrinsic_width(self):
        return self.size[1]

    def do_get_intrinsic_height(self):
        return self.size[0]

    def do_get_intrinsic_aspect_ratio(self):
        return self.size[1] / self.size[0]

    def do_snapshot(self, snapshot, width, height):
        if not self.texture:
            return
        snapshot.save()
        if self.upright:
            wide, tall = width * 1080 / self.size[1], height * 1440 / self.size[0]      # the whole picture of the sensor
            snapshot.push_clip(Graphene.Rect().init(0, 0, width, height))
            snapshot.append_texture(self.texture, Graphene.Rect().init((width - wide) / 2, (height - tall) / 2, wide, tall))
            snapshot.pop()
        elif self.mirror:
            snapshot.translate(Graphene.Point().init(width, height))
            snapshot.rotate(90)
            snapshot.scale(-1, 1)
        else:
            snapshot.translate(Graphene.Point().init(width, 0))
            snapshot.rotate(90)
        if not self.upright:
            whole, rows = self.texture.get_width() / self.size[0], self.texture.get_height() / self.size[1]
            above = self.top / self.size[1] * width
            snapshot.push_clip(Graphene.Rect().init(0, 0, height, width))
            snapshot.append_texture(self.texture, Graphene.Rect().init((1 - whole) / 2 * height, -above, whole * height, rows * width))
            snapshot.pop()
        snapshot.restore()
        if self.grid:
            colour = Gdk.RGBA()
            colour.parse('rgba(255,255,255,.5)')
            for third in (1, 2):
                snapshot.append_color(colour, Graphene.Rect().init(third * width / 3, 0, 1, height))
                snapshot.append_color(colour, Graphene.Rect().init(0, third * height / 3, width, 1))
            if self.level and not (self.tips and self.tips.wanted):
                self.level.draw(snapshot, width, height, self.mirror)
        if self.tips:
            self.tips.draw(snapshot, width, height)
        if self.count:
            self.number(snapshot, width)
        if self.circle:
            x, y, side = (v * width for v in self.circle)
            mark = Gsk.RoundedRect()
            mark.init_from_rect(Graphene.Rect().init(x - side / 2, y - side / 2, side, side), side / 2)
            colour = Gdk.RGBA()
            colour.parse('rgba(255,255,255,.7)')
            snapshot.append_border(mark, [1.5] * 4, [colour] * 4)
        if self.page:
            outline(snapshot, self.page, width, height)
        if self.guide:
            self.guide.draw(snapshot, width, height, self.texture, self.turn)
        if self.spot:
            side = width / 8
            mark = Gsk.RoundedRect()
            mark.init_from_rect(Graphene.Rect().init(self.spot[0] * width - side / 2, self.spot[1] * height - side / 2,
                                                     side, side), side / 8)
            colour = Gdk.RGBA()
            colour.parse('#ffd54a')
            snapshot.append_border(mark, [2] * 4, [colour] * 4)
            icons = []
            if self.lock is not None:
                icons.append((f'changes-{"prevent" if self.lock else "allow"}-symbolic', *self.padlock(width, height)))
            if self.light:
                x, y = self.light[0] * width, self.light[1] * height
                mark.init_from_rect(Graphene.Rect().init(x - side / 2, y - side / 2, side, side), side / 2)
                snapshot.append_border(mark, [2] * 4, [colour] * 4)
                icons.append(('display-brightness-symbolic', x, min(y + (side + LOCK) / 2, height - LOCK / 2)))
            for name, x, y in icons:
                icon = Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).lookup_icon(name, None, LOCK, 1, Gtk.TextDirection.NONE, 0)
                snapshot.save()
                snapshot.translate(Graphene.Point().init(x - LOCK / 2, y - LOCK / 2))
                icon.snapshot_symbolic(snapshot, LOCK, LOCK, [colour])
                snapshot.restore()
