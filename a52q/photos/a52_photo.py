#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Portrait viewfinder and shutter for the installed A52 still camera."""
from dataclasses import replace
from datetime import datetime
import itertools
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_version('Graphene', '1.0')
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, GObject, Graphene, Gtk, Pango

import gst_run
from media_review import Review, volume_keys

SESSION = Path(__file__).with_name('session').is_dir()
if SESSION:
    import beauty
    import camera_view
    import filters
    import finder
    import clip
    import gif
    import level
    import mark
    import my_filter
    import photo_session
    import place
    import portrait
    import qr
    import scan
    import scene
    import suggest
    import voice

COMMAND = Path.home() / '.local/bin/a52-photo'
LENSES = {
    'main': 'cci@ac4a000/i2c-bus@0/camera@2d',
    'front': 'cci@ac4b000/i2c-bus@0/camera@1a',
    'wide': 'cci@ac4a000/i2c-bus@1/camera@2d',
    'macro': 'cci@ac4b000/i2c-bus@0/camera@3f',
}
# Label, preview lens, optional JPEG helper mode. As on the stock camera the binned sizes come
# first: full resolution is for good light.
CHOICES = (('Main Photo · 16 MP', 'main', 'photo'),
           ('Front Photo · 8 MP', 'front', 'photo'),
           ('Main Night · 16 MP', 'main', 'night'),
           ('Main · 64 MP', 'main', None),
           ('Front · 32 MP', 'front', None))
HDR_SERVICE = Path('/usr/lib/systemd/system/a52q-mf@.service.d/50-a52q-hdr.conf')
if HDR_SERVICE.is_file():
    CHOICES += (('Main HDR · 16 MP', 'main', 'hdr'),
                ('Front Night · 8 MP', 'front', 'night'),
                ('Front HDR · 8 MP', 'front', 'hdr'),
                ('Ultra-wide Night · 12 MP', 'wide', 'night'),
                ('Ultra-wide HDR · 12 MP', 'wide', 'hdr'),
                ('Macro HDR · 5 MP', 'macro', 'hdr'))
if SESSION and (portrait.ROOT / 'h/portrait').is_file():
    CHOICES += (('Main Portrait · 16 MP', 'main', 'portrait'),)
if SESSION and (portrait.FRONT_ROOT / 'h/front').is_file():
    CHOICES += (('Front Portrait · 8 MP', 'front', 'portrait'),)
import panorama
STITCHER = SESSION and panorama.STOCK.is_file()
if STITCHER or panorama.LIB.is_file():
    CHOICES += (('Main Panorama', 'main', 'panorama'),)
if SESSION:
    CHOICES += (('Main Food · 16 MP', 'main', 'food'),)
CHOICES += (('Ultra-wide · 12 MP', 'wide', None),
            ('Macro · 5 MP', 'macro', None))
import pro
try:
    pro.profile()
except ValueError:
    pass
else:
    CHOICES += (('Main Pro · 16 MP', 'main', 'pro'),)
WIDTH, HEIGHT = 360, 480
OPTIONS = Path(GLib.get_user_config_dir()) / 'a52-photo.json'
TIMERS = 0, 2, 5, 10        # as on the stock camera
VOLUME = 'shutter', 'zoom', 'sound'      # what its volume keys can do, here and in A52 Video
KEPT = dict(filter='Filter', angle='Angle', full='64 MP')       # what the app forgets when it is closed, unless told otherwise. As on stock
# Where the stock camera has beauty. Its Photo mode chooses HDR by itself.
BEAUTY = {*(('front', mode) for mode in ('photo', 'night', 'hdr', 'portrait', None)),
          ('main', 'photo'), ('main', 'hdr'), ('main', 'portrait'), ('wide', None), ('wide', 'hdr')}
SCREEN = Path('/sys/class/backlight/ae94000.dsi.0')
PULL = 24                   # pixels down on the shutter until a burst starts
TOUCHED = 3                 # s that a touched place counts for at least, as on stock
NO_ROOM = 'Could not start. Check the free space.'
SETTLE = 1000               # ms from the white screen to the photo
UNUSED = 120                # s without a touch or a photo until the app closes, as on stock


def sweep_view():
    path = '/base/soc@0/' + LENSES['main']
    return f'''libcamerasrc camera-name="{path}" !
        video/x-raw,format=NV12,width=1920,height=1088,framerate=30/1 !
        queue leaky=downstream max-size-buffers=1 max-size-bytes=0 !
        videorate drop-only=true ! video/x-raw,framerate=6/1 ! videocrop bottom=8 !
        videoconvert ! video/x-raw,format=RGB !
        videoflip video-direction=90r ! appsink name=view sync=false drop=true
        max-buffers=1 wait-on-eos=false'''


def wide_view():
    # As many pixels as stock takes, 3264x2448 there. This camera has no such stream with 30 pictures a second.
    return f'''libcamerasrc name=camera camera-name="/base/soc@0/{LENSES['main']}" !
        video/x-raw,format=NV12,width=3840,height=2176,framerate=30/1 !
        appsink name=view sync=false drop=true max-buffers=1 wait-on-eos=false'''


def viewfinder(lens, manual=None):
    path = '/base/soc@0/' + LENSES[lens]
    settings = manual.preview() if manual else ''
    rotate = '90r' if lens != 'front' else '90l ! videoflip video-direction=horiz'
    return f'''libcamerasrc name=camera {settings}camera-name="{path}" !
        video/x-raw,format=NV12,width=1440,height=1080,framerate=30/1 !
        queue leaky=downstream max-size-buffers=1 ! videorate drop-only=true !
        video/x-raw,framerate=12/1 ! videoconvertscale !
        video/x-raw,format=RGB,width={HEIGHT},height={WIDTH},pixel-aspect-ratio=1/1 !
        videoflip video-direction={rotate} ! appsink name=view sync=false drop=true
        max-buffers=1 wait-on-eos=false'''


def direct_view(lens, manual=None, metering=None):
    settings = manual.preview() if manual else ''
    if metering:
        settings += f'ae-metering-mode={photo_session.METERING[metering]} '
    return f'''libcamerasrc name=camera {settings}camera-name="/base/soc@0/{LENSES[lens]}" !
        video/x-raw,format=NV12,width=1440,height=1080,framerate=30/1 !
        appsink name=view sync=false drop=true max-buffers=1 wait-on-eos=false'''


def pictures():
    folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES)
    return Path(folder or Path.home() / 'Pictures') / 'A52 Photo'


def videos():
    return Path(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_VIDEOS) or Path.home() / 'Videos')


def destination(lens, mode):
    prefix = f'{lens}-{mode}' if mode else lens
    name = datetime.now().strftime(f'A52-{prefix}-%Y%m%d-%H%M%S-%f.jpg')
    return pictures() / name


def save(lens, mode=None, manual=None, tone=None, spot=None):
    output = destination(lens, mode)
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # The helper bounds the camera and encoder separately and cleans its scratch.
    args = [COMMAND, '--camera', lens]
    if mode:
        args.extend(['--mode', mode])
    if manual:
        args.extend(manual.options())
    if mode == 'pro' and tone:
        args.extend(tone.options())
    if spot:
        args.extend(['--touch', *(f'{v:.4f}' for v in spot)])
    subprocess.run([*args, output], check=True, stdout=subprocess.DEVNULL)
    return output


class Last(Review):
    """The last photo, small beside the shutter as on stock. A touch opens it."""
    def __init__(self):
        super().__init__('View photo', 'Loupe', 'org.gnome.Loupe.desktop')
        self.small = Gtk.Image(pixel_size=56)
        self.set_size_request(56, 56)
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.add_css_class('last')

    def saved(self, path):
        film = path.suffix == '.mp4'
        self.viewer, self.desktop_id = ('Livi', 'org.sigxcpu.Livi.desktop') if film else ('Loupe', 'org.gnome.Loupe.desktop')
        title = 'Play clip' if film else 'View photo'
        self.set_tooltip_text(f'{title} in {self.viewer}')
        self.update_property([Gtk.AccessibleProperty.LABEL], [title])
        self.set_icon_name('media-playback-start-symbolic' if film else 'image-x-generic-symbolic')
        super().saved(path)
        if not film:
            threading.Thread(target=self.load, args=(path,), daemon=True).start()

    def load(self, path):
        try:
            picture = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), 224, 224, True).apply_embedded_orientation()
        except GLib.Error:      # HEIF without its loader keeps the icon
            return
        size = picture.get_width(), picture.get_height()
        side = min(size)
        picture = picture.new_subpixbuf(*((v - side) // 2 for v in size), side, side)
        GLib.idle_add(self.show_small, path, Gdk.Texture.new_for_pixbuf(picture))

    def show_small(self, path, picture):
        if path == self.path:
            self.small.set_from_paintable(picture)
            self.set_child(self.small)


class Floating(Gtk.Button):
    """An extra shutter button that the finger can put anywhere, as in Samsung's app. at: 0 to 1 of the room there is"""
    def __init__(self, at, moved):
        super().__init__(icon_name='camera-photo-symbolic', halign=Gtk.Align.START, valign=Gtk.Align.START, visible=False)
        self.update_property([Gtk.AccessibleProperty.LABEL], ['Floating shutter'])
        for name in ('osd', 'circular'):
            self.add_css_class(name)
        self.set_size_request(64, 64)
        self.at, self.moving = at, False
        drag = Gtk.GestureDrag(propagation_phase=Gtk.PropagationPhase.CAPTURE)     # before the click
        drag.connect('drag-update', self.drag)
        drag.connect('drag-end', lambda *_: self.moving and moved(self.at))
        drag.connect('drag-begin', lambda *_: setattr(self, 'moving', False))
        self.add_controller(drag)

    def room(self):
        return [max(1, size - 64) for size in (self.get_parent().get_width(), self.get_parent().get_height())]

    def place(self):
        for side, at, room in zip(('margin-start', 'margin-top'), self.at, self.room()):
            self.set_property(side, round(at * room))

    def drag(self, gesture, x, y):
        if not self.moving and math.hypot(x, y) < 13:       # stock's threshold
            return
        self.moving = True
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        _, left, top = gesture.get_start_point()
        finger = self.compute_point(self.get_parent(), Graphene.Point().init(left + x, top + y))[1]
        self.at = [max(0, min(1, v / room)) for v, room in zip((finger.x - left, finger.y - top), self.room())]
        self.place()


class Photo(Gtk.Application):
    def __init__(self):
        super().__init__(application_id='org.a52q.Photo')
        self.window = None
        self.session = None
        self.notice = None
        self.mode = 'idle'
        self.camera = self.capture_mode = None      # until the viewfinder runs
        self.closing = False
        self.sweep = None
        self.frame = None
        self.last = None
        self.spot = self.point = self.metered = None     # metered: in Pro the exposure's place, where it has one of its own
        self.latched = self.locking = False     # the touched place stays, its exposure is to be locked when it has settled
        self.finder = finder.Finder() if SESSION else None
        if SESSION:
            self.finder.level = level.Level()
        self.hold = level.Hold(self.pose) if SESSION else None
        self.where = place.Place(lambda text: setattr(self, 'notice', text)) if SESSION else None
        self.next_zoom = 1
        self.timer = 0
        self.options = dict(shape='3:4', timer=0, grid=False, codes=True, pages=True, scenes=True, group=True, mirror=False, hdr=True, place=False, palm=True, tips=False, mark=0, corner=0, high=False, serif=False, words='', pull='burst', volume='shutter', flash=0, metering='centre', heif=False, filter=None, strength=10,
                            nights=0, floating=False, at=[.86, .63], keep=False, last=None, voice=False, kept=[], wide=False)
        self.codes = qr.Reader(lambda text: GLib.idle_add(self.show_code, text)) if SESSION else None
        if self.codes:
            self.used = None, 0
        self.pages = scan.Reader(lambda corners: GLib.idle_add(self.show_page, corners)) if SESSION and (scan.ROOT / 'h/docscan').is_file() else None
        self.gif = None         # a GIF or a Quick take that is being made
        self.shot = self.newest = 0     # the numbers of the last capture and of the one that the small picture shows
        self.locked = False     # a Quick take goes on without the finger
        self.awake, self.active = 0, time.monotonic()       # the screen stays on; the last touch or photo
        self.palm = scene.Palm(lambda: GLib.idle_add(self.wave)) if SESSION and (scene.ROOT / 'h/hand').is_file() else None
        self.voice = voice.Voice(lambda: GLib.idle_add(self.told)) if SESSION and (voice.ROOT / 'h/voice').is_file() else None
        self.scenes = scene.Detector() if SESSION and (scene.ROOT / 'h/scene').is_file() else None
        self.held, self.moved = None, False      # by the finger that is on the viewfinder
        self.dishes = scene.Dish(lambda *found: GLib.idle_add(self.show_dish, *found)) if SESSION and (scene.ROOT / 'h/food').is_file() else None
        self.tips = suggest.Guide(self.finder.level) if SESSION and (scene.ROOT / 'h/compose').is_file() else None
        if SESSION:
            self.finder.tips = self.tips
            finder.scan = lambda *picture: [reader.look(*picture) for reader in (self.codes, self.pages, self.scenes, self.dishes, self.palm, self.tips, self.gif) if reader]
        self.beauty = beauty.Beauty() if SESSION and (beauty.ROOT / 'h/beauty').is_file() else None
        if self.beauty:
            self.options.update(beauty.STOCK)
        try:
            stored = json.loads(OPTIONS.read_text())
            if stored['shape'] in photo_session.SHAPES and stored['timer'] in TIMERS:
                self.options.update(shape=stored['shape'], timer=stored['timer'], grid=stored['grid'] is True, codes=stored.get('codes') is not False,
                                    pages='auto' if stored.get('pages') == 'auto' else stored.get('pages') is not False, scenes=stored.get('scenes') is not False,
                                    group=stored.get('group') is not False, hdr=stored.get('hdr') is not False,
                                    mirror=stored.get('mirror') is True, place=stored.get('place') is True, palm=stored.get('palm') is not False, tips=stored.get('tips') is True,
                                    mark=max(0, min(3, int(stored.get('mark', 0)))), corner=max(0, min(1, float(stored.get('corner', 0)))),
                                    high=stored.get('high') is True, serif=stored.get('serif') is True,
                                    words=str(stored.get('words', ''))[:mark.LONGEST], pull='gif' if stored.get('pull') == 'gif' else 'burst',
                                    volume=stored['volume'] if stored.get('volume') in VOLUME else 'shutter', heif=stored.get('heif') is True,
                                    flash=max(0, min(2, int(stored.get('flash', 0)))), metering=stored['metering'] if stored.get('metering') in photo_session.METERING else 'centre', nights=max(0, int(stored.get('nights', 0))),
                                    floating=stored.get('floating') is True, voice=stored.get('voice') is True, keep=stored.get('keep') is True, last=stored.get('last'),
                                    at=[max(0, min(1, float(v))) for v, _ in zip(stored.get('at', self.options['at']), 'xy', strict=True)],
                                    kept=[name for name in KEPT if name in stored.get('kept', ())], wide=stored.get('wide') is True,
                                    filter=stored['filter'] if 'filter' in stored.get('kept', ()) and stored.get('filter') in filters.names() else None,
                                    strength=max(0, min(filters.STRONGEST, int(stored.get('strength', filters.STRONGEST)))))
                if self.beauty:
                    self.options.update({side: [max(0, min(beauty.STRONGEST, int(level))) for level, _ in zip(stored[side], beauty.LEVELS, strict=True)]
                                         for side in beauty.STOCK if side in stored})
        except (OSError, ValueError, KeyError, TypeError, NameError):
            pass

    def do_activate(self):
        if self.window:
            self.window.present()
            return
        Gtk.Settings.get_default().set_property('gtk-interface-color-scheme', Gtk.InterfaceColorScheme.DARK)      # as on stock: a white one colours selfies
        self.window = Gtk.ApplicationWindow(application=self, title='A52 Photo')
        self.window.set_default_size(360, 640)
        self.window.connect('close-request', self.close)
        self.window.connect('notify::is-active', self.focus)
        self.window.connect('unmap', self.hidden)
        self.window.connect('realize', self.watch)
        bar = Gtk.HeaderBar()
        self.lens = Gtk.DropDown.new_from_strings([label for label, _, _ in CHOICES])
        self.lens.connect('notify::selected', self.switch)
        bar.set_title_widget(self.lens)
        if SESSION:
            bar.pack_end(self.option_menu())
        self.window.set_titlebar(bar)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_bottom(16)
        self.preview = Gtk.Picture(vexpand=True, can_shrink=True)
        self.preview.set_content_fit(Gtk.ContentFit.CONTAIN)
        touch = Gtk.GestureClick()
        touch.connect('released', self.aim)
        self.preview.add_controller(touch)
        anything = Gtk.EventControllerLegacy(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        anything.connect('event', lambda *_: setattr(self, 'active', time.monotonic()))
        self.window.add_controller(anything)
        hold = Gtk.GestureLongPress()
        hold.connect('pressed', lambda _, x, y: not self.held and self.can_lock() and (hold.set_state(Gtk.EventSequenceState.CLAIMED), self.aim(hold, 1, x, y)))
        self.preview.add_controller(hold)
        self.zoom_bar = finder.ZoomBar(self.set_zoom, self.swap_lens) if SESSION else Gtk.Box(visible=False)
        self.use_keys = volume_keys(self.window, lambda: self.options['volume'], self.zoom_bar.step if SESSION else None, self.tap, self.burst, self.let_go)
        self.status = Gtk.Label(label='', wrap=True,
                                justify=Gtk.Justification.CENTER)
        self.shutter = Gtk.Button(label='Open camera', halign=Gtk.Align.CENTER)
        self.shutter.set_size_request(192, 56)
        self.shutter.add_css_class('pill')
        self.shutter.add_css_class('suggested-action')
        self.shutter.connect('clicked', self.tap)
        self.pulled = self.spent = False     # spent: one burst for each pull, also when it ends by itself
        pull = Gtk.GestureDrag()
        pull.connect('drag-begin', self.let_go)
        pull.connect('drag-update', self.pull)
        pull.connect('drag-end', self.let_go)
        self.shutter.add_controller(pull)
        press = Gtk.GestureLongPress()
        press.connect('pressed', self.film)
        self.shutter.add_controller(press)
        press.group(pull)       # one finger for both
        self.review = Last()
        self.review.connect('clicked', self.view_photo)
        self.other = Gtk.Button(icon_name='camera-switch-symbolic', tooltip_text='Front or back camera', valign=Gtk.Align.CENTER)
        self.other.update_property([Gtk.AccessibleProperty.LABEL], ['Front or back camera'])
        self.other.set_size_request(56, 56)
        self.other.add_css_class('circular')
        self.other.connect('clicked', self.turn_around)
        row = Gtk.CenterBox(start_widget=self.review, center_widget=self.shutter, end_widget=self.other)
        self.panel = Gtk.Grid(column_spacing=8, row_spacing=6, halign=Gtk.Align.CENTER)
        self.panel.set_visible(False)
        self.temps = (None, *(p[0] for p in pro.presets()))
        fields = [('Shutter', [f'{s} s' for s in pro.SPEEDS] + ['Auto'], len(pro.SPEEDS)),
                  ('ISO', [str(i) for i in pro.ISO] + ['Auto'], len(pro.ISO)),
                  ('White balance', ['Auto'] + [f'{t} K' for t in self.temps[1:]], 0)]
        self.pickers = []
        for i, (name, labels, default) in enumerate(fields):
            picker = Gtk.DropDown.new_from_strings(labels)
            picker.set_selected(default)
            picker.connect('notify::selected', self.adjust)
            self.pickers.append((picker, default))
            field = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            field.append(Gtk.Label(label=name))
            field.append(picker)
            self.panel.attach(field, i, 0, 1, 1)
        self.peaking = False        # sharp edges are green
        self.auto_focus = Gtk.ToggleButton(label='Auto', active=True)
        self.auto_focus.update_property([Gtk.AccessibleProperty.LABEL], ['Auto focus'])
        self.auto_focus.connect('toggled', self.adjust)
        self.near = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 10, .1)
        self.near.update_property([Gtk.AccessibleProperty.LABEL], ['Focus, from far to near'])
        self.near.set_draw_value(True)
        self.near.set_value_pos(Gtk.PositionType.RIGHT)
        self.near.set_format_value_func(lambda _, near: f'{100 / near:.0f} cm' if near >= 1 else f'{1 / near:.1f} m' if near else '∞')
        self.near.set_hexpand(True)
        self.near.set_size_request(110, 42)
        self.near.connect('value-changed', self.pull_focus)
        if SESSION:
            finder.held(self.near, self.peak)
        self.ev_bar = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER, visible=False)
        self.ev_bar.append(Gtk.Label(label='Brightness'))
        self.bias = Gtk.DropDown.new_from_strings([f'{v:+g} EV' if v else '0 EV' for v in pro.EV])
        self.bias.set_selected(pro.EV.index(0))
        self.bias.connect('notify::selected', self.adjust)
        self.ev_bar.append(self.bias)
        self.blur = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 7, 1)
        self.blur.update_property([Gtk.AccessibleProperty.LABEL], ['Background blur'])
        self.blur.set_round_digits(0)
        self.blur.set_value(5)
        self.blur.set_draw_value(True)
        self.blur.connect('value-changed', self.strength)
        self.blur.set_value_pos(Gtk.PositionType.RIGHT)
        self.blur.set_size_request(200, 42)
        self.blur_bar = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER, visible=False)
        self.blur_bar.append(Gtk.Label(label='Blur'))
        self.blur_bar.append(self.blur)
        self.food_bar = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER, visible=False)
        self.warmth = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 8, 1)
        self.warmth.update_property([Gtk.AccessibleProperty.LABEL], ['From cold to warm'])
        self.warmth.set_round_digits(0)
        self.warmth.set_value(4)
        self.warmth.add_mark(4, Gtk.PositionType.BOTTOM, None)
        self.warmth.set_size_request(180, 42)
        self.warmth.connect('value-changed', self.show_food)
        self.around = Gtk.ToggleButton(label='Blur', active=True)
        self.around.connect('toggled', self.show_food)
        for widget in (Gtk.Label(label='Colour'), self.warmth, self.around):
            self.food_bar.append(widget)
        if SESSION:
            self.dish = filters.Food()
            drag = Gtk.GestureDrag()
            drag.connect('drag-begin', self.grab)
            drag.connect('drag-update', self.drag)
            drag.connect('drag-end', self.drop)
            self.preview.add_controller(drag)
            swipe = Gtk.GestureSwipe()
            swipe.connect('begin', lambda gesture, finger: setattr(self, 'landed', gesture.get_point(finger)[1:]))
            swipe.connect('swipe', self.swipe)
            self.preview.add_controller(swipe)
            self.zoom_bar.pinch(self.preview, touch, hold, drag, swipe)
        reset = Gtk.Button(label='Reset')
        reset.connect('clicked', self.reset_pro)
        focus_row = Gtk.Box(spacing=6)
        for widget in (Gtk.Label(label='Focus'), self.auto_focus, self.near):
            focus_row.append(widget)
        self.panel.attach(focus_row, 0, 1, 3, 1)
        self.tone = pro.Tone()
        self.tone_field = Gtk.DropDown.new_from_strings([k.title() for k in pro.TONE_FIELDS])
        self.tone_field.connect('notify::selected', self.select_level)
        self.level = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -10, 10, 1)
        self.level.set_round_digits(0)
        self.level.set_value(0)
        self.level.set_draw_value(True)
        self.level.set_value_pos(Gtk.PositionType.RIGHT)
        self.level.set_hexpand(True)
        self.level.set_size_request(144, 42)
        self.level.add_mark(0, Gtk.PositionType.BOTTOM, None)
        self.level.connect('value-changed', self.adjust_level)
        tone_row = Gtk.Box(spacing=6)
        tone_row.append(self.tone_field)
        tone_row.append(self.level)
        tone_row.append(reset)
        self.panel.attach(tone_row, 0, 2, 3, 1)
        self.select_level()
        self.show_zoom()
        self.show_exposure()
        for widget in (self.preview, self.zoom_bar, self.panel, self.ev_bar, self.blur_bar, self.food_bar, self.status, row):
            box.append(widget)
            if widget != self.preview:      # that one goes from edge to edge
                widget.set_margin_start(10)
                widget.set_margin_end(10)
        self.white = Gtk.Box(visible=False)     # the flash of Front
        self.white.add_css_class('white')
        css = Gtk.CssProvider()
        css.load_from_string('.white { background: white; } .narrow > button { padding-left: 8px; padding-right: 8px; } .last { padding: 0; }')
        Gtk.StyleContext.add_provider_for_display(self.window.get_display(), css, 600)
        over = Gtk.Overlay(child=box)
        self.code = Gtk.Label(ellipsize=Pango.EllipsizeMode.END, max_width_chars=22)
        self.visit = Gtk.Button(label='Open')
        self.visit.connect('clicked', self.use_code)
        copy = Gtk.Button(label='Copy')
        copy.connect('clicked', self.use_code)
        self.code_bar = Gtk.Box(spacing=8, visible=False)
        for name in ('osd', 'toolbar'):
            self.code_bar.add_css_class(name)
        for widget in (self.code, self.visit, copy):
            self.code_bar.append(widget)
        self.scan_key = Gtk.Button(label='Scan', halign=Gtk.Align.CENTER, visible=False)
        self.scan_key.add_css_class('osd')
        self.scan_key.set_size_request(120, 44)
        self.scan_key.connect('clicked', self.take_page)
        self.scanning, self.steady, self.waits = None, scan.Steady() if SESSION else None, None
        found = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER, valign=Gtk.Align.START, margin_top=8)
        self.hint_key = Gtk.Button(halign=Gtk.Align.CENTER, visible=False)
        self.hint_key.add_css_class('osd')
        self.hint_key.set_size_request(160, 44)
        self.hint_key.connect('clicked', self.take_hint)
        self.hint, self.counted, self.flower = None, False, False
        for widget in (self.code_bar, self.scan_key, self.hint_key):
            found.append(widget)
        over.add_overlay(found)
        self.floating = Floating(self.options['at'], lambda at: self.keep_options(dict(at=at)))
        self.floating.connect('clicked', self.tap)
        self.shutter.bind_property('sensitive', self.floating, 'sensitive', GObject.BindingFlags.DEFAULT)
        over.add_overlay(self.floating)
        over.add_overlay(self.white)
        if self.pages:
            self.editor = scan.Editor(self.pages.scanner, self.scanned)
            over.add_overlay(self.editor)
        self.window.set_child(over)
        last = self.options['last']
        if last in (['main', None], ['front', None]) and 'full' not in self.options['kept']:
            last = [last[0], 'photo']
        if self.options['keep'] and last in (choices := [list(c[1:]) for c in CHOICES]):
            self.lens.set_selected(choices.index(last))
        self.window.present()
        self.window.get_display().get_dmabuf_formats()      # GTK makes the list at first use, here and not in the camera's thread
        GLib.timeout_add(60, self.display)

    def option_menu(self):
        """Shape, timer, grid lines, QR codes, documents, scene optimizer, group selfie, palm, voice control, mirrored selfies, location tags, watermark, HDR, flash, metering, burst or GIF, volume keys, format, extra shutter button, first mode, what is kept, filter and beauty. The choice is kept."""
        grid = Gtk.Grid(column_spacing=12, row_spacing=10)
        rows = itertools.count()

        def add(title, widget):
            row = next(rows)
            grid.attach(Gtk.Label(label=title, xalign=0), 0, row, 1, 1)
            grid.attach(widget, 1, row, 1, 1)

        self.words = Gtk.Entry(text=self.options['words'], placeholder_text=mark.NAME, max_length=mark.LONGEST, width_chars=8, hexpand=True)
        self.words.update_property([Gtk.AccessibleProperty.LABEL], ['Text of the watermark'])
        self.words.connect('changed', lambda entry: (self.keep_options(dict(words=entry.get_text().strip())), self.pose()))
        self.option_keys = {}
        for name, title, values, labels in (
                ('shape', 'Shape', photo_session.SHAPES, photo_session.SHAPES),
                ('timer', 'Timer', TIMERS, ['Off', *(f'{t} s' for t in TIMERS[1:])]),
                ('grid', 'Grid lines', (False, True), ['Off', 'On']),
                ('codes', 'QR codes', (False, True), ['Off', 'On']),
                *([('pages', 'Documents', (False, True, 'auto'), ['Off', 'On', 'Auto'])] if self.pages else []),
                *([('scenes', 'Scene optimizer', (False, True), ['Off', 'On'])] if self.scenes else []),
                *([('tips', 'Shot suggestions', (False, True), ['Off', 'On'])] if self.tips else []),
                ('group', 'Wide group selfie', (False, True), ['Off', 'On']),
                *([('palm', 'Show palm', (False, True), ['Off', 'On'])] if self.palm else []),
                *([('voice', 'Voice control', (False, True), ['Off', 'On'])] if self.voice else []),
                ('mirror', 'Mirror selfies', (False, True), ['Off', 'On']),
                ('hdr', 'Auto HDR', (False, True), ['Off', 'On']),
                ('place', 'Location tags', (False, True), ['Off', 'On']),
                ('mark', 'Watermark', (0, 1, 2, 3), ['Off', 'A52', 'Date', 'Both']),
                ('corner', 'Its place', (0, .5, 1), ['Left', 'Middle', 'Right']),
                ('high', 'Its height', (False, True), ['Below', 'Above']),
                ('serif', 'Its font', (False, True), ['Plain', 'Serif']),
                ('flash', 'Flash', (0, 1, 2), ['Off', 'Auto', 'On']),
                ('metering', 'Metering in Pro', tuple(photo_session.METERING), ['Centre', 'Matrix', 'Spot']),
                ('pull', 'Pull the shutter', ('burst', 'gif'), ['Burst', 'GIF']),
                ('volume', 'Volume keys', VOLUME, ['Shutter', 'Zoom', 'Sound']),
                ('heif', 'Format', (False, True), ['JPEG', 'HEIF']),
                ('floating', 'Floating shutter', (False, True), ['Off', 'On']),
                ('keep', 'Start in', (False, True), ['Photo', 'Last mode'])):
            keys = Gtk.Box(homogeneous=True)
            keys.add_css_class('linked')
            keys.add_css_class('narrow')
            for value, label in zip(values, labels):
                key = Gtk.ToggleButton(label=label, active=value == self.options[name])
                if keys.get_first_child():
                    key.set_group(keys.get_first_child())
                key.connect('toggled', self.choose, name, value)
                keys.append(key)
                self.option_keys[name, value] = key
            add(title, keys)
            if name == 'serif':
                add('Its text', self.words)
        keys = Gtk.Box(homogeneous=True)
        keys.add_css_class('linked')
        keys.add_css_class('narrow')
        for name, label in KEPT.items():
            key = Gtk.ToggleButton(label=label, active=name in self.options['kept'])
            key.connect('toggled', self.choose_kept, name)
            keys.append(key)
            self.option_keys['kept', name] = key
        add('Keep', keys)
        names = self.filter_names = [None, *filters.names()]
        if names[1:]:
            self.filter = Gtk.DropDown.new_from_strings(['None', *names[1:]])
            self.filter.set_selected(names.index(self.options['filter']))
            self.filter.set_hexpand(True)
            choice = Gtk.Box(spacing=4)
            choice.append(self.filter)
            self.new_filter, self.no_filter = (Gtk.Button(icon_name=icon, tooltip_text=tip) for icon, tip in (
                ('list-add-symbolic', 'New filter from a picture'), ('user-trash-symbolic', 'Delete this filter')))
            for key, act in ((self.new_filter, self.pick_picture), (self.no_filter, self.delete_filter)):
                key.update_property([Gtk.AccessibleProperty.LABEL], [key.get_tooltip_text()])
                key.connect('clicked', act)
                choice.append(key)
            self.new_filter.set_visible(my_filter.ROOT.is_dir())
            self.no_filter.set_visible(filters.is_own(self.options['filter']))
            self.strong = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, filters.STRONGEST, 1)
            self.strong.update_property([Gtk.AccessibleProperty.LABEL], ['Filter strength'])
            self.strong.set_round_digits(0)
            self.strong.set_draw_value(True)
            self.strong.set_value_pos(Gtk.PositionType.RIGHT)
            self.strong.set_size_request(144, 42)
            self.strong.set_value(self.options['strength'])
            self.strong.set_sensitive(self.options['filter'] is not None)
            for widget, signal in ((self.filter, 'notify::selected'), (self.strong, 'value-changed')):
                widget.connect(signal, self.choose_filter, names)
            add('Filter', choice)
            add('Strength', self.strong)
        self.faces = []
        for title in beauty.LEVELS if self.beauty else ():
            scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, beauty.STRONGEST, 1)
            scale.update_property([Gtk.AccessibleProperty.LABEL], [title])
            scale.set_round_digits(0)
            scale.set_draw_value(True)
            scale.set_value_pos(Gtk.PositionType.RIGHT)
            scale.connect('value-changed', self.choose_beauty)
            self.faces.append(scale)
            add(title, scale)
        self.menu = Gtk.ScrolledWindow(child=grid, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True)
        menu = Gtk.MenuButton(icon_name='open-menu-symbolic', popover=Gtk.Popover(child=self.menu))
        menu.update_property([Gtk.AccessibleProperty.LABEL], ['Shape, timer, grid lines, QR codes, documents, scene optimizer, group selfie, palm, voice control, mirrored selfies, location tags, watermark, HDR, flash, metering, burst or GIF, volume keys, format, extra shutter button, first mode, what is kept, filter and beauty'])
        menu.get_popover().connect('show', self.show_options)
        return menu

    def show_options(self, *_):
        """The LED is on the back. Front has the white screen, which cannot tell yet when it is dark enough."""
        self.menu.set_max_content_height(max(200, self.window.get_height() - 120))
        lens, mode = CHOICES[self.lens.get_selected()][1:]
        for scale, level in zip(self.faces, self.options['front' if lens == 'front' else 'back'] if self.faces else ()):
            scale.handler_block_by_func(self.choose_beauty)
            scale.set_value(level)
            scale.handler_unblock_by_func(self.choose_beauty)
            scale.set_sensitive((lens, mode) in BEAUTY)
        for value in (0, 1, 2):
            self.option_keys['flash', value].set_sensitive(
                self.lights_up(mode) and lens in ('main', 'front'))
        for (name, _), key in self.option_keys.items():
            if name in ('corner', 'high', 'serif'):
                key.set_sensitive(self.options['mark'])
            if name == 'metering':
                key.set_sensitive(mode == 'pro' and None in self.by_hand())
        self.words.set_sensitive(self.options['mark'] & 1)

    def lights_up(self, mode):
        """In Pro the 3A library measures the flash, so exposure has to be automatic."""
        return mode in ('photo', None) or mode == 'pro' and self.by_hand() == (None, None)

    def flash(self):
        """The flash setting where it counts: 1 if it is dark, 2 always"""
        wanted = self.options['flash'] if self.lights_up(self.capture_mode) else 0
        return wanted if self.camera in ('main', 'front') else 0

    def light(self, on, half=False):
        """The whole screen white and as bright as it gets, as Samsung's camera does for a selfie. In Night it is half white and no brighter."""
        if on == self.white.get_visible():
            return
        self.white.set_visible(on)
        self.white.set_opacity(.5 if half else 1)
        self.window.fullscreen() if on else self.window.unfullscreen()
        try:
            if on:
                self.dimmed = None if half else int((SCREEN / 'brightness').read_text())
            if self.dimmed is None:
                return
            level = int((SCREEN / 'max_brightness').read_text()) if on else self.dimmed
            Gio.bus_get_sync(Gio.BusType.SYSTEM).call_sync(
                'org.freedesktop.login1', '/org/freedesktop/login1/session/auto', 'org.freedesktop.login1.Session',
                'SetBrightness', GLib.Variant('(ssu)', ('backlight', SCREEN.name, level)), None,
                Gio.DBusCallFlags.NONE, 500, None)
        except (OSError, ValueError, GLib.Error) as error:
            print(f'Screen brightness: {error}', flush=True)

    def choose(self, key, name, value):
        if not key.get_active():
            return
        self.keep_options({name: value})
        self.cancel()
        self.pose()
        if name == 'mark':
            self.show_options()
        if name == 'volume':
            self.use_keys()
        if name == 'voice':
            self.notice = 'Say ' + ', '.join(voice.WORDS[:-1]) + ' or ' + voice.WORDS[-1] if value else None
        if name == 'place' and self.session:
            self.where.run(value)
        if self.session:
            if self.spot and name == 'shape' and self.session.direct:
                self.forget()
            self.shape()

    def pose(self):
        """What the next photo gets besides its look: how the phone is held and where, and two of the choices"""
        if self.session:
            self.session.turn, self.session.mirror, self.session.place = self.hold.turn, self.options['mirror'], self.where
            kind = self.options['mark']
            self.session.mark = (kind & 1 and (self.options['words'] or mark.NAME), kind & 2, *(self.options[name] for name in ('corner', 'high', 'serif'))) if kind else None
            self.session.hdr = self.options['hdr'] and self.capture_mode != 'food'      # as on stock
            self.session.metering = self.options['metering'] if self.capture_mode == 'pro' else None
        for helper in filter(None, (self.beauty, self.scenes, self.palm, self.tips)):
            helper.turn = self.hold.turn

    def keep_options(self, changed):
        self.options.update(changed)
        try:
            OPTIONS.parent.mkdir(parents=True, exist_ok=True)
            OPTIONS.write_text(json.dumps(self.options))
        except OSError as error:
            print(f'Options not kept: {error.strerror}', flush=True)

    def choose_kept(self, key, name):
        self.keep_options(dict(kept=[other for other in KEPT if (key.get_active() if other == name else other in self.options['kept'])],
                               wide=self.wide()))

    def wide(self):
        """Front has two angles where the zoom starts at 1, and shows the wide one"""
        return SESSION and self.zoom_bar.steps[0] == self.zoom_bar.zoom == 1

    def choose_filter(self, *args):
        name = args[-1][self.filter.get_selected()]
        self.keep_options(dict(filter=name, strength=round(self.strong.get_value())))
        self.strong.set_sensitive(name is not None)
        self.no_filter.set_visible(filters.is_own(name))
        self.show_tone()

    def pick_picture(self, *_):
        pictures = Gtk.FileFilter()
        pictures.add_pixbuf_formats()
        Gtk.FileDialog(title='Picture to use as a filter', default_filter=pictures).open(self.window, None, self.picked)

    def picked(self, dialog, result):
        try:
            picture = dialog.open_finish(result).get_path()
        except GLib.Error:      # nothing chosen
            return
        self.make_filter(picture)
        if self.mode == 'idle':     # the dialog had closed the camera
            self.open_preview()

    def make_filter(self, picture):
        self.new_filter.set_sensitive(False)
        self.notice = 'Making the filter…'
        threading.Thread(target=self.mix, args=(picture,), daemon=True).start()

    def mix(self, picture):
        try:
            name, notice = my_filter.make(picture), None
        except (OSError, ValueError, subprocess.SubprocessError, GLib.Error) as error:
            name, notice = None, str(error) if type(error) is ValueError else 'Could not make the filter'
        GLib.idle_add(self.mixed, name, notice)

    def mixed(self, name, notice):
        self.new_filter.set_sensitive(True)
        self.notice = notice or f'{name} is ready'
        if name:
            self.filter_names.append(name)
            self.filter.get_model().append(name)
            self.filter.set_selected(len(self.filter_names) - 1)

    def delete_filter(self, *_):
        place = self.filter.get_selected()
        name = self.filter_names[place]
        self.filter.set_selected(0)
        del self.filter_names[place]
        self.filter.get_model().remove(place)
        filters.file(name).unlink(missing_ok=True)

    def choose_beauty(self, *_):
        side = 'front' if CHOICES[self.lens.get_selected()][1] == 'front' else 'back'
        self.keep_options({side: [round(scale.get_value()) for scale in self.faces]})
        self.show_tone()

    def look(self):
        """What changes the picture: Pro's tone, Food, or beauty and the filter in the modes where the stock camera has them"""
        if self.capture_mode == 'pro':
            return self.tone
        if self.capture_mode == 'food':
            return self.dish
        look = None
        if SESSION and self.options['filter'] and self.capture_mode in ('photo', None):
            look = filters.Filter(self.options['filter'], self.options['strength'])
        front = self.camera == 'front'
        if self.beauty and (self.camera, self.capture_mode) in BEAUTY:
            levels = self.options['front' if front else 'back']
            if front or any(levels):        # Front always gets the skin tone, as on stock
                self.beauty.front, self.beauty.levels, self.beauty.then = front, levels, look
                return self.beauty
        return look

    def shape(self):
        """The viewfinder shows the part that the photo will have."""
        self.session.shape = photo_session.SHAPES[0] if self.capture_mode == 'portrait' else self.options['shape']
        w, h = photo_session.picture_size(self.camera, self.capture_mode or 'native', self.session.shape)
        scale = min(1440 / w, 1080 / h)
        self.finder.size = tuple(round(side * scale / 2) * 2 for side in (w, h))     # a clip can only be cut at even places
        self.finder.top = (1080 - self.finder.size[1]) // 2
        self.finder.grid = self.options['grid']
        self.finder.level.run(self.finder.grid or bool(self.tips) and self.options['tips'])
        if self.tips:
            self.tips.size = self.finder.size
        self.finder.invalidate_size()
        self.show_food()

    def show_food(self, *_):
        """Food: the circle in the viewfinder, and what the camera's picture goes through"""
        if not self.session:
            return
        self.dish.warmth, self.dish.blur = round(self.warmth.get_value()), self.around.get_active()
        rows, columns = self.finder.size
        along, down = self.dish.middle
        self.finder.circle = None
        if self.capture_mode == 'food' and self.dish.blur:
            self.finder.circle = ((.5 - down) * 1080 / columns + .5, ((along - .5) * 1440 + rows / 2) / columns,
                                  self.dish.size * 1440 / columns)
        self.finder.invalidate_contents()
        self.show_tone()

    def show_dish(self, point, middle, size):
        """Food: the circle goes around the dish that was found, unless it was moved since."""
        if self.mode == 'preview' and self.finder.circle and not self.held and self.dish.middle == point:
            self.dish.middle, self.dish.size = middle, size
            self.show_food()

    def grab(self, _gesture, x, y):
        """Food: move the circle, or change its size at the edge. Pro: move the place for focus or exposure."""
        self.held, self.moved = None, False
        if self.mode == 'preview' and self.latched and self.capture_mode == 'pro':
            self.held = next((name for name in ('metered', 'spot') if self.hits(getattr(self, name), *self.shown(x, y))), None)
            if self.held and not self.metered and all(self.automatic()):
                self.held = 'metered'    # as on stock this is the one that comes off
        if self.mode == 'preview' and self.finder.circle:
            place, middle = self.place(x, y), self.dish.middle
            away = self.distance(place, middle) / (self.dish.size / 2)
            if away < 1.3:
                self.held = (x, y), (middle[0] - place[0], middle[1] - place[1]) if away < .8 else None
        self.pulls = bool(self.held)

    def drag(self, gesture, x, y):
        self.moved = self.moved or max(abs(x), abs(y)) > 8      # then it is no touch
        if isinstance(self.held, str):
            if self.mode == 'preview' and max(abs(x), abs(y)) > 8:
                gesture.set_state(Gtk.EventSequenceState.CLAIMED)
                _, left, top = gesture.get_start_point()
                setattr(self, self.held, tuple(min(max(p, 0), 1) for p in self.shown(left + x, top + y)[:2]))
        elif self.held and self.mode == 'preview':
            start, move = self.held
            place = self.place(start[0] + x, start[1] + y)
            if move:
                self.dish.middle = tuple(min(max(p + m, 0), 1) for p, m in zip(place, move))
            else:
                self.dish.size = min(max(2 * self.distance(place, self.dish.middle), self.dish.SIZES[0]), self.dish.SIZES[2])
            self.show_food()

    def drop(self, _gesture, x, y):
        if self.held and self.mode == 'preview' and max(abs(x), abs(y)) > 8:
            if isinstance(self.held, str):
                self.part()
            else:
                self.session.focus(self.dish.middle)
        self.held = None

    def part(self):
        """Pro: focus or exposure was moved to another place. Both are one again where they meet."""
        if self.metered and self.hits(self.metered, *self.spot, *self.shown(0, 0)[2:]):
            self.spot, self.metered = getattr(self, self.held), None
        stays = self.held == 'spot' and self.metered is not None
        self.point = self.sensor(self.spot)
        self.session.focus(self.point, stays, stays, self.metered and self.sensor(self.metered))
        if not stays:
            self.aimed, self.locking = time.monotonic(), self.automatic()[1]

    def place(self, x, y):
        """A point of the window in the picture of the sensor, 0 to 1. For the back cameras, that is turned clockwise."""
        rows, columns = self.finder.size
        w, h = self.preview.get_width(), self.preview.get_height()
        scale = min(w / columns, h / rows)
        return (y - h / 2) / scale / 1440 + .5, .5 - (x - w / 2) / scale / 1080

    @staticmethod
    def distance(one, other):
        """Of the long side of the picture"""
        return math.hypot(one[0] - other[0], (one[1] - other[1]) * 3 / 4)

    def ready_label(self):
        seconds = self.options['timer'] if self.capture_mode != 'panorama' else 0
        return 'Take photo' + (f' · {seconds} s' if seconds else '')

    def cancel(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        if self.mode == 'preview' and self.capture_mode != 'panorama':
            self.shutter.set_label(self.ready_label())

    def tick(self):
        self.left -= 1
        if self.left > 0 or not self.fresh():
            self.shutter.set_label(f'Cancel · {max(self.left, 1)}')
            return True
        self.timer = 0
        self.shoot()
        return False

    def view_photo(self, *_):
        if self.mode in ('idle', 'preview') and not self.closing:
            self.review.open_saved(self.window, SimpleNamespace(set_text=self.tell))

    def tell(self, text):
        self.notice = text
        self.status.set_text(text)

    def watch(self, window):
        window.get_surface().connect('notify::state', self.focus)

    def seen(self):
        return self.window.is_active() and not self.window.get_surface().get_state() & (Gdk.ToplevelState.SUSPENDED | Gdk.ToplevelState.MINIMIZED)

    def focus(self, *_):
        if not self.seen():     # a menu takes the focus away for an instant as it opens
            GLib.timeout_add(300, lambda: not self.seen() and self.hidden())
        elif self.mode == 'idle' and not self.closing:      # as on stock: live whenever the app is in front
            self.open_preview()

    def hidden(self, *_):
        if self.mode in ('preview', 'switch', 'shutter', 'sweep', 'processing'):
            self.halt('stop', 'Finishing photo…' if self.mode == 'processing' else 'Closing camera…')

    def close(self, *_):
        if self.mode == 'idle':
            return False
        self.closing = True
        self.hidden()
        return True

    def controls(self, enabled, held=False):
        self.shutter.set_sensitive(enabled or held)     # GTK takes the finger off a button that goes off, even for an instant
        self.lens.set_sensitive(enabled)
        self.other.set_sensitive(enabled)
        self.panel.set_sensitive(enabled)
        if self.peaking:
            self.peak(False)
        self.ev_bar.set_sensitive(enabled)
        self.blur_bar.set_sensitive(enabled)
        self.food_bar.set_sensitive(enabled)
        self.zoom_bar.set_sensitive(enabled)

    def set_zoom(self, zoom):
        if self.tips:
            self.tips.again(.1)
        if self.session:
            self.session.magnify(zoom)
            if self.spot and self.session.direct:
                # As on stock a locked exposure outlives the zoom, focus and white balance go on. In Pro the focus stays too.
                if self.latched and self.capture_mode == 'pro':
                    if self.session.fixed:
                        self.session.fix(True, False)
                else:
                    self.locking, self.latched = False, self.session.fixed
                    self.spot = self.spot if self.latched else None
                    self.session.focus(None, keep=self.latched)
        if 'angle' in self.options['kept'] and self.zoom_bar.steps[0] == 1 and self.wide() != self.options['wide']:
            self.keep_options(dict(wide=self.wide()))

    def swap_lens(self, zoom):
        self.next_zoom = zoom
        _, lens, mode = CHOICES[self.lens.get_selected()]
        self.lens.set_selected([c[1:] for c in CHOICES].index(self.beside(lens, mode)))

    @staticmethod
    def beside(lens, mode):
        """The same mode of the other lens on the back, if it has that"""
        other = ('main', mode or 'photo') if lens == 'wide' else ('wide', None if mode == 'photo' else mode)
        return other if other in [c[1:] for c in CHOICES] else None

    def swipe(self, gesture, fast_x, fast_y):
        """Up or down changes between the back and Front, with stock's limits: 40 units, and closer to straight than 50 degrees."""
        x, y = (now - then for now, then in zip(gesture.get_point(gesture.get_last_updated_sequence())[1:], self.landed))
        if (self.mode != 'preview' or self.pulls or not self.lens.get_sensitive() or max(abs(x), abs(y)) < 40
                or abs(fast_y) <= max(abs(fast_x), 50) or math.degrees(math.atan2(abs(y), abs(x))) < 50):
            return
        self.turn_around()

    def turn_around(self, *_):
        """The other side, in the same mode if it has that"""
        _, lens, mode = CHOICES[self.lens.get_selected()]
        choices, other = [c[1:] for c in CHOICES], 'main' if lens == 'front' else 'front'
        same = other, mode if lens in ('main', 'front') or mode else 'photo'
        self.lens.set_selected(choices.index(same if same in choices else (other, 'photo')))

    def strength(self, *_):
        if self.session and self.capture_mode == 'portrait':
            self.session.level = round(self.blur.get_value())

    def can_lock(self):
        """Where stock locks focus and exposure: Main, in Pro what is not set by hand"""
        return (self.camera == 'main' and self.capture_mode != 'food' and self.session
                and (self.session.direct or self.capture_mode == 'portrait') and not self.finder.guide and any(self.automatic()))

    def automatic(self):
        """Focus and exposure: whether the camera sees to them"""
        by_hand = self.capture_mode == 'pro'
        return not by_hand or self.auto_focus.get_active(), not by_hand or None in self.by_hand()

    def shown(self, x, y):
        """A point of the window in the picture shown there, 0 to 1, and the size of that in the window"""
        w, h = self.preview.get_width(), self.preview.get_height()
        rows, columns = self.finder.size
        scale = min(w / columns, h / rows)
        return (x - w / 2) / scale / columns + .5, (y - h / 2) / scale / rows + .5, scale * columns, scale * rows

    @staticmethod
    def hits(spot, x, y, width, height):
        """Is this in the mark around the spot?"""
        return spot and max(abs(spot[0] - x), abs(spot[1] - y) * height / width) < 1 / 16

    def sensor(self, spot):
        """The same point in the sensor's picture. The preview is that turned clockwise, Front is a mirror."""
        # The part of the camera's picture that the viewfinder shows
        down, across = self.finder.size[0] / 1440, self.finder.size[1] / 1080
        x, y = (spot[0] - .5) * across + .5, (spot[1] - .5) * down + .5
        return (1 - y, 1 - x) if self.camera == 'front' else (y, 1 - x)

    def aim(self, gesture, _presses, x, y):
        """
        Focus and exposure follow the touched part, see release(). Main Portrait also keeps it sharp, until it is touched again.
        After a long press, or a touch of the padlock, they and the white balance stay as they are, until the next touch.
        """
        blurs = (self.camera, self.capture_mode) == ('main', 'portrait')
        if self.mode != 'preview' or self.closing or self.moved or not self.session or not (blurs or self.session.direct):
            return
        if self.finder.circle:
            place = self.place(x, y)
            if all(0 <= p < 1 for p in place):
                self.dish.middle = place
                self.show_food()
                self.session.focus(place)
                if self.dishes:
                    self.dishes.find(place)
            return
        x, y, *size = self.shown(x, y)
        if 0 <= x < 1 and 0 <= y < 1:
            locks = isinstance(gesture, Gtk.GestureLongPress)
            if self.spot and self.can_lock() and not locks:
                left, above = (abs(p * side - at) for p, side, at in zip((x, y), size, self.finder.padlock(*size)))
                if max(left, above) < finder.LOCK * .75:
                    if self.latched:
                        self.forget()
                    else:
                        self.latched, self.locking = True, self.automatic()[1]
                    return
            again = not locks and self.hits(self.spot, x, y, *size)
            self.spot, self.metered = None if again and not blurs else (x, y), None
            point = self.sensor((x, y))
            if blurs:
                self.session.spot = point
            self.point = point if self.spot else None
            self.session.focus(self.point)
            self.aimed, self.latched, self.locking = time.monotonic(), locks, locks and self.automatic()[1]
            self.even_out()

    def release(self, photo=False):
        """As in Samsung's app: after a while a touched place no longer counts once the scene has changed or a photo is taken."""
        if not self.spot or not self.session:
            return
        late = time.monotonic() - self.aimed > TOUCHED
        if self.locking and self.mode == 'preview' and (late or self.session.steady):
            self.locking = False
            self.session.fix(True, True)
        elif late and not self.latched and self.session.direct and (photo or self.mode == 'preview' and self.session.moved):
            self.forget()

    def forget(self):
        self.spot = self.point = self.metered = None
        self.latched = self.locking = False
        self.session.spot = None        # Portrait's sharp place
        self.session.focus(None)
        self.even_out()

    def even_out(self):
        """As on stock a touch, and its end, take back the brightness chosen for a usual photo. In Pro it stays."""
        if self.capture_mode == 'photo':
            self.bias.set_selected(pro.EV.index(0))

    def by_hand(self):
        """Shutter and ISO by hand in Pro, None for Auto, the last choice of each"""
        return tuple((*values, None)[picker.get_selected()]
                     for values, (picker, _) in zip((pro.SPEEDS, pro.ISO), self.pickers))

    def show_exposure(self):
        _, lens, mode = CHOICES[self.lens.get_selected()]
        self.ev_bar.set_visible((lens, mode) == ('main', 'photo') or mode == 'pro' and None in self.by_hand())

    def adjust(self, *_):
        self.show_exposure()
        if self.mode == 'preview' and self.capture_mode in ('pro', 'photo'):
            settings = self.settings()
            if self.session and self.session.adjust(settings):
                self.manual = settings
                self.flower = False     # to be added again
            else:
                self.halt('switch', 'Applying settings…')

    def pull_focus(self, *_):
        if self.auto_focus.get_active():
            self.auto_focus.set_active(False)
        else:
            self.adjust()

    def peak(self, on):
        """While a finger holds the focus slider, sharp edges are green, as in the stock camera."""
        self.peaking = on
        self.show_tone()

    def select_level(self, *_):
        key = pro.TONE_FIELDS[self.tone_field.get_selected()]
        self.level.update_property([Gtk.AccessibleProperty.LABEL], [key.title()])
        self.level.set_value(getattr(self.tone, key))

    def adjust_level(self, *_):
        key = pro.TONE_FIELDS[self.tone_field.get_selected()]
        self.tone = replace(self.tone, **{key: round(self.level.get_value())})
        self.show_tone()

    def show_tone(self):
        if self.session:
            look = self.look()
            tables = None if look == pro.Tone() else getattr(look, 'tables', look)
            if self.peaking and self.capture_mode == 'pro':
                tables = filters.Peaking(self.zoom_bar.zoom, tables)
            self.session.tables = tables

    def reset_tone(self):
        self.tone = pro.Tone()
        self.show_tone()
        self.tone_field.set_selected(0)
        self.level.set_value(0)

    def reset_pro(self, *_):
        if self.spot and self.session:
            self.forget()
        self.reset_tone()
        self.bias.set_selected(pro.EV.index(0))
        for picker, default in self.pickers:
            picker.set_selected(default)
        self.auto_focus.set_active(True)

    def settings(self):
        _, lens, mode = CHOICES[self.lens.get_selected()]
        ev = pro.EV[self.bias.get_selected()]
        if (lens, mode) == ('main', 'photo') and ev:
            return pro.AutoExposure(ev)
        if mode != 'pro':
            return None
        focus = None if self.auto_focus.get_active() else round(self.near.get_value(), 1)
        held = self.by_hand()
        return pro.Shot(*held, focus, self.temps[self.pickers[2][0].get_selected()], ev if None in held else None)

    def switch(self, *_):
        _, lens, mode = CHOICES[self.lens.get_selected()]
        self.keep_options(dict(last=[lens, mode]))
        self.panel.set_visible(mode == 'pro')
        self.blur_bar.set_visible(mode == 'portrait')
        self.food_bar.set_visible(mode == 'food')
        self.show_zoom()
        self.show_exposure()
        if self.mode == 'preview':
            modes = (mode, self.capture_mode)
            biased = 'photo' in modes and pro.EV[self.bias.get_selected()]
            if not SESSION and lens == self.camera and not biased and not {'pro', 'panorama'}.intersection(modes):
                # Only uncompensated automatic Main still modes share the live stream.
                self.capture_mode = mode
            else:
                self.halt('switch', 'Switching camera…')

    def show_zoom(self):
        """A new lens or mode starts at 1×, unless a zoom button asked for the lens. Portrait has no zoom, as on stock."""
        if not SESSION:
            return
        _, lens, mode = CHOICES[self.lens.get_selected()]
        self.zoom_bar.lens = lens
        self.zoom_bar.set_visible(mode in ('photo', 'night', 'hdr', 'pro', 'food') or lens in ('wide', 'macro'))
        # Front has its two angles in place of the other lens
        angles = lens == 'front' and mode in ('photo', 'night', 'hdr')
        self.zoom_bar.steps = (1, photo_session.NARROW, 2, 4, 10) if angles else finder.ZOOMS
        self.zoom_bar.keys[0].set_visible(angles or lens == 'wide' or lens == 'main' and self.beside(lens, mode) is not None)
        wide = self.options['wide'] and 'angle' in self.options['kept']
        zoom, self.next_zoom = (1 if wide else photo_session.NARROW) if angles else self.next_zoom, 1
        self.zoom_bar.set(zoom)

    def pull(self, gesture, _x, y):
        if self.pulled and isinstance(self.gif, clip.Clip) and y < -PULL and not self.locked:
            self.locked = True
            self.status.set_text('Recording · Touch the button to stop')
        if y >= PULL and not self.spent and self.burst():
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)       # no click on release

    def burst(self):
        """As in Samsung's app: the shutter button pulled down and held, or a volume key held, takes a burst or makes a GIF."""
        if self.pulled or self.barred() or self.mode != 'preview' or self.timer or not self.fresh() or \
                self.capture_mode not in ('photo', None) or not hasattr(self.session, 'hold'):
            return False
        path, look = destination(self.camera, self.capture_mode), self.look()
        look = getattr(look, 'then', look)              # as on stock without beauty
        moving = self.options['pull'] == 'gif'
        if moving and (self.session.full or self.options['filter']):
            self.notice = 'No GIF with ' + ('this many megapixels' if self.session.full else 'a filter')
            return False
        if moving:
            self.session.details, self.session.note = {}, None
            try:
                self.gif = gif.Gif(path.with_suffix('.gif'), self.finder.size, *self.upright())
            except OSError:
                self.spent, self.notice = True, NO_ROOM
                return False
        if moving or self.session.hold(lambda n: path.with_stem(f'{path.stem}-{n:02}'), look):
            self.pulled = self.spent = True
            self.shot += 1
            self.mode = 'processing'
            self.controls(False, held=True)
            self.review.set_sensitive(False)
            self.status.set_text('Making a GIF until you let go' if moving else 'Taking photos until you let go')
        return self.pulled

    def film(self, gesture, *_):
        """As in Samsung's app: the shutter button held down records a clip, with the finger pushed up it goes on without it."""
        if self.pulled or self.mode != 'preview' or self.timer or not self.fresh() or self.session.fallback or \
                self.capture_mode not in ('photo', None) or not self.finder:
            return
        if self.session.full or self.options['filter']:
            self.notice = 'No video with ' + ('this many megapixels' if self.session.full else 'a filter')
            return
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        name = datetime.now().strftime('A52-%Y%m%d-%H%M%S.mp4')
        self.session.details, self.session.note = {}, None
        at = self.where.now()
        try:
            self.gif = clip.Clip(videos() / name, self.finder.size, *self.upright(),
                                 ['-metadata', f'location={at[0]:+08.4f}{at[1]:+09.4f}/'] if at else [])
        except OSError:
            self.notice = NO_ROOM
            return
        self.shot += 1
        self.pulled, self.locked, self.mode = True, False, 'processing'
        self.controls(False, held=True)
        self.review.set_sensitive(False)
        self.status.set_text('Recording until you let go · Push up to go on without the finger')

    def upright(self):
        return photo_session.upright(self.session.core['CAMERAS'][self.camera][5], self.camera,
                                     dict(turn=self.session.turn, mirror=self.session.mirror))

    def let_go(self, *_):
        self.spent = False
        if self.locked:         # the next touch ends the clip
            self.locked = False
        elif self.pulled:
            self.end_hold()

    def end_hold(self):
        pulled, self.pulled, self.locked = self.pulled, False, False    # first, as the button goes off and lets go once more
        if pulled:
            if self.gif:
                moving, self.gif = self.gif, None
                threading.Thread(target=lambda shot=self.shot: GLib.idle_add(self.saved, moving.finish(), shot)).start()
            else:
                self.session.release()
            if self.mode == 'processing':
                self.shutter.set_sensitive(False)
                self.shutter.set_label('Saving…')

    def halt(self, mode, text):
        self.cancel()
        self.end_hold()
        self.mode = mode
        self.controls(False)
        self.status.set_text(text)
        self.stop.set()

    def barred(self):
        return not self.shutter.get_sensitive() or self.closing or self.pages and self.editor.get_visible()

    def tap(self, *_):
        if self.barred():
            return
        if self.mode == 'idle':
            self.open_preview()
        elif self.mode == 'sweep':
            self.halt('stitch', 'Finishing sweep…')
        elif self.mode == 'processing' and isinstance(self.gif, clip.Clip):      # with a volume key
            self.end_hold()
        elif self.mode == 'preview' and self.fresh() and self.capture_mode == 'panorama':
            self.mode = 'sweep'
            self.lens.set_sensitive(False)
            self.shutter.set_label('Finish')
            self.started = time.monotonic()
            if STITCHER:
                self.sweep.start(self.hold.turn)
            self.collecting.set()
        elif self.mode == 'preview' and self.timer:
            self.cancel()
        elif self.mode == 'preview' and self.fresh() and self.options['timer']:
            self.count(self.options['timer'])
        elif self.mode == 'preview' and self.fresh():
            self.shoot()

    def count(self, seconds):
        self.left = seconds
        self.shutter.set_label(f'Cancel · {self.left}')
        self.timer = GLib.timeout_add(1000, self.tick)

    def wave(self):
        """Front sees an open palm. As on stock the photo follows after the timer, or after 2 s."""
        if self.palm.wanted and self.mode == 'preview' and not self.timer and not self.closing and self.shutter.get_sensitive() and self.fresh():
            self.count(self.options['timer'] or 2)

    def told(self):
        """One of the words was said. As on stock it is the same as a tap on the shutter button."""
        if self.options['voice'] and self.mode == 'preview' and not self.timer and self.capture_mode != 'panorama':
            self.tap()

    def shoot(self):
        if self.mode == 'preview':
            self.active = time.monotonic()
            self.capture_tone = self.look()
            if self.session is None or self.session.fallback:
                self.halt('shutter', 'Hold still…')
                return
            night = self.capture_mode == 'night'
            if (self.camera == 'front' and not self.white.get_visible()
                    and (self.flash() == 2 or (self.flash() or night) and self.session.advice == 'Flash')):
                self.mode = 'processing'
                self.controls(False)
                self.session.details = {}
                self.light(True, night)
                GLib.timeout_add(SETTLE, self.lit)
                return
            self.session.flash = self.flash()
            if self.scenes and self.camera != 'front' and self.capture_mode in ('photo', 'hdr', None):
                self.capture_tone = scene.Tone(self.scenes.scene if self.optimizes() else 0, self.capture_tone)
            try:
                output = destination(self.camera, self.capture_mode)
                if self.options['heif'] and self.capture_mode in ('photo', None):       # only there, as on stock
                    output = output.with_suffix('.heic')
                if self.scanning:       # hidden until it is straightened
                    output = output.with_name('.' + destination('scan', None).name)
                self.session.shot = self.shot + 1
                accepted = self.session.press(output, self.capture_tone)
            except OSError:
                accepted = False
            if not accepted:
                self.notice, self.scanning = 'Camera busy. Try again.', None
                self.light(False)
                self.controls(True)
                return
            self.mode = 'processing'
            self.shot += 1
            self.controls(False)
            self.review.set_sensitive(False)
            self.shutter.set_label('Saving…')
            self.status.set_text('Hold still… Saving photo')

    def lit(self):
        """The exposure has followed the white screen by now."""
        if self.mode == 'processing':
            self.mode = 'preview'
            self.shoot()
        return False

    def go_on(self):
        self.light(False)
        self.release(True)
        self.review.set_sensitive(True)
        if self.mode == 'processing':
            self.mode = 'preview'
            self.controls(True)
            self.shutter.set_label(self.ready_label())
            self.status.set_text(self.notice)

    def saved(self, output, shot=None, note=None):
        late = shot not in (None, self.shot)        # finished in the background, and by now the camera does something else
        corners, self.scanning = (None, self.scanning) if late else (self.scanning, None)
        if output and corners:
            self.editor.open(output, scan.turned(corners, self.session.details['turn']))
        elif output and (shot or self.shot) >= self.newest:       # a small one can be ready before the one in front of it
            self.newest = shot or self.shot
            self.review.saved(output)
        self.notice = ('Saved in ' + output.parent.name if output else
                       'Could not save. Check the light and free space.')
        if output and (note or not late and getattr(self.session, 'note', None)):
            self.notice = note or self.session.note
        if output and not late and getattr(self.session, 'plain', False):
            self.notice = f'Saved without blur, no {self.session.missing} found'
        if not late:
            self.go_on()

    def open_preview(self):
        self.sweep = None
        self.active = time.monotonic()
        self.controls(False)
        _, self.camera, self.capture_mode = CHOICES[self.lens.get_selected()]
        try:
            self.manual = self.settings()
        except ValueError:
            self.controls(True)
            self.mode = 'idle'
            self.shutter.set_label('Open camera')
            self.status.set_text('Pro settings unavailable. Check the camera profile.')
            return
        self.session = self.notice = self.spot = self.point = self.metered = self.scanning = None
        self.counted = self.flower = self.latched = self.locking = False
        if self.capture_mode == 'portrait':
            kind = portrait.Front if self.camera == 'front' else portrait.Portrait
            self.session = kind(lambda output, *more: GLib.idle_add(self.saved, output, *more))
            if self.palm and self.camera == 'front':
                self.session.watch = self.palm.look_rgb
            self.strength()
            self.shape()
        elif SESSION and self.capture_mode != 'panorama':
            # Food is a usual photo with an effect.
            self.session = photo_session.Session(self.camera, 'photo' if self.capture_mode == 'food' else self.capture_mode, self.manual,
                                                 lambda output, *more: GLib.idle_add(self.saved, output, *more))
            self.session.zoom = self.zoom_bar.zoom
            self.dish.middle, self.dish.size = (.5, .5), self.dish.SIZES[1]
            self.shape()
        if self.hold:
            self.hold.run(True)
            self.where.run(self.options['place'])
        if self.capture_mode == 'panorama':
            self.sweep = panorama.Stitcher(camera_view.Direct(self.sweep_picture)) if STITCHER else panorama.Sweep()
        if self.finder:
            self.finder.guide = self.sweep if STITCHER else None
            if self.finder.guide:
                self.finder.size, self.finder.top, self.finder.grid, self.finder.circle = panorama.Stitcher.SIZE, 0, False, None
                self.finder.invalidate_size()
        self.pose()
        self.stop = threading.Event()
        self.last = self.frame = None
        self.mode = 'preview'
        self.status.set_text('Opening camera…')
        self.collecting = threading.Event()
        self.shutter.set_label('Start sweep' if self.capture_mode == 'panorama' else self.ready_label())
        threading.Thread(target=self.worker, args=(False,)).start()

    def worker(self, capture):
        output = text = None
        try:
            if capture:
                if self.capture_mode == 'panorama':
                    output = self.sweep.save(pictures(), *([self.where.now()] if STITCHER else []))
                elif self.manual:
                    output = save(self.camera, self.capture_mode, self.manual, self.capture_tone)
                else:
                    full = self.session and self.session.full and self.camera == 'main'
                    output = save(self.camera, self.capture_mode, spot=self.point if full else None)
                text = 'Saved in ' + output.parent.name + '\n' + output.name
            else:
                os.environ['LIBCAMERA_CAMSS_CAMERAS'] = 'front,uw,macro'
                os.environ['LIBCAMERA_CAMSS_FRAME_DURATION'] = '1'
                # The same tuning and shading correction as the photo
                os.environ['A52Q_TUNING_VARIANT'] = 'samsung'
                os.environ['LIBCAMERA_CAMSS_TINTLESS'] = '1'
                # Phase detection for the focus of Main, as stock
                os.environ['LIBCAMERA_CAMSS_PD'] = '1'
                if self.capture_mode == 'panorama' and STITCHER:
                    gst_run.run(wide_view(), 86400, on_frame=self.sweep.camera, stop=self.stop)
                elif self.capture_mode == 'panorama':
                    gst_run.run(sweep_view(), 120, on_frame=self.sweep_frame, stop=self.stop,
                                frame_bytes=panorama.W * panorama.H * 3)
                else:
                    stream = viewfinder(self.camera, self.manual) if self.manual else viewfinder(self.camera)
                    if self.session:
                        view = direct_view(self.camera, self.manual, self.session.metering) if self.session.direct else stream
                        try:
                            self.session.run(view, self.update, self.stop)
                        except Exception:
                            if self.camera == 'main' or self.capture_mode == 'portrait' or self.session.ready or self.stop.is_set():
                                raise
                            # The auxiliary RAW route can also fail before PIX starts.
                            print(f'{self.camera}: retrying preview without RAW', flush=True)
                            self.session = None
                        finally:
                            if self.beauty:
                                self.beauty.close()
                            if self.pages:
                                self.pages.scanner.close()
                            for reader in (self.scenes, self.dishes, self.palm, self.tips):
                                if reader:
                                    reader.box.close()
                    if self.session is None:
                        gst_run.run(stream, 120, on_frame=self.update,
                                    stop=self.stop, frame_bytes=WIDTH * HEIGHT * 3)
        except Exception as exc:
            print(type(exc).__name__, str(exc).splitlines()[:1], flush=True)
            text = ('Could not save. Check free space and close other camera apps.'
                    if capture else 'Preview unavailable. Close other camera apps and try again.')
            if capture and self.capture_mode == 'pro':
                text = 'Could not confirm Pro settings. Try Auto focus or reset.'
            if capture and self.capture_mode == 'hdr':
                text = 'HDR could not save. Try Photo or Night instead.'
        GLib.idle_add(self.finished, text, output)

    def sweep_frame(self, pixels):
        if self.collecting.is_set() and not self.stop.is_set():
            self.sweep.observe(pixels)
        self.update(panorama.preview(pixels))

    def sweep_picture(self, picture):
        if self.collecting.is_set() and not self.stop.is_set():
            self.sweep.observe(picture)
        self.update(picture)

    def update(self, pixels):
        self.frame = (time.monotonic(), pixels)
        if not isinstance(pixels, bytes):
            GLib.idle_add(self.paint)

    def paint(self):
        """The camera's own picture, as soon as it is there"""
        frame = self.frame
        if frame and not isinstance(frame[1], bytes) and self.mode in ('preview', 'processing', 'sweep'):
            self.show(finder.direct(frame[1]) if self.finder.guide else frame[1], frame[1])

    def show(self, *picture):
        """With what is drawn over it"""
        self.finder.mirror = self.camera == 'front'
        self.finder.spot = self.spot
        self.finder.lock = self.latched if self.can_lock() else None
        both = self.latched and self.capture_mode == 'pro' and all(self.automatic())
        self.finder.light = (self.metered or self.spot) if both else None
        self.finder.show(*picture)
        if self.preview.get_paintable() != self.finder:
            self.preview.set_paintable(self.finder)

    def fresh(self):
        return self.last is not None and time.monotonic() - self.last < 1

    def draw(self, data):
        """A small RGB preview, from the modes that change it"""
        width, height = (288, 512) if self.capture_mode == 'panorama' else (WIDTH, HEIGHT)
        if self.capture_mode == 'pro':
            data = self.tone.preview(data, width, height)
        texture = Gdk.MemoryTexture.new(width, height, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(data), width * 3)
        if self.capture_mode == 'portrait':
            self.show(texture, None, True)
        else:
            self.preview.set_paintable(texture)

    def show_code(self, text):
        """A QR code is in view. Nothing opens by itself."""
        if not self.codes.wanted or text == self.used[0] and time.monotonic() < self.used[1]:
            return
        title, self.link, self.content = qr.meaning(text)
        self.used = text, 0
        self.code.set_text(title)
        self.visit.set_visible(self.link is not None)
        self.code_bar.set_visible(True)
        self.code_until = time.monotonic() + 10

    def use_code(self, button):
        if button is self.visit:
            Gtk.UriLauncher.new(self.link).launch(self.window, None, None)
        else:
            self.window.get_clipboard().set(self.content)
        self.code_until = 0
        self.used = self.used[0], time.monotonic() + 10     # it is still in view

    def optimizes(self):
        """The stock app's rule: not with a filter or beauty, and not for Macro"""
        return (self.options['scenes'] and self.camera in ('main', 'wide') and not self.options['filter']
                and not any(self.options.get('back', ())))

    def expose(self, flower):
        """The only scene in the exposure tables of Samsung's back cameras: a flower gets 0.4 EV less, on top of the user's choice."""
        if flower != self.flower:
            self.flower = flower
            ev = getattr(self.manual, 'ev', None) or 0
            if flower:
                ev = max(-20, min(20, int(ev * (8 if ev < 0 else 12) - 4))) / 10
            self.session.command(f'set exposure-value {ev:g}')

    def show_page(self, corners):
        """A page is in view, or no longer."""
        self.finder.page = corners if self.pages.wanted else None
        self.finder.invalidate_contents()
        self.scan_key.set_visible(self.finder.page is not None)
        by_itself = self.options['pages'] == 'auto' and not self.option_keys['pages', 'auto'].get_mapped()     # not under the open menu
        ratio = self.finder.get_intrinsic_aspect_ratio()
        width = min(self.preview.get_width(), self.preview.get_height() * ratio)
        self.waits = self.steady(self.finder.page if by_itself else None, width, width / ratio)
        if self.waits:
            self.take_page()

    def take_page(self, *_):
        if self.finder.page and self.mode == 'preview' and self.fresh():
            self.scanning = self.finder.page
            self.shoot()

    def offer(self, advice):
        """The stock app's 'Use Macro mode' and 'Use Night mode'. The second one stops after three viewfinders without a touch."""
        hint = {'Macro': ('macro', None), 'Night': (self.camera, 'night')}.get(advice)
        if (self.camera not in (('main',) if advice == 'Macro' else ('main', 'wide')) or hint not in [c[1:] for c in CHOICES]
                or self.scan_key.get_visible() or self.pages and self.editor.get_visible()):
            hint = None
        if hint and advice == 'Night' and not self.counted:
            if self.options['nights'] < 3:
                self.counted = True
                self.keep_options(dict(nights=self.options['nights'] + 1))
            else:
                hint = None
        if hint != self.hint:
            self.hint = hint
            self.hint_key.set_label(f'Use {advice} mode' if hint else '')
            self.hint_key.set_visible(hint is not None)

    def take_hint(self, *_):
        if self.hint and self.mode == 'preview':
            if self.hint[1] == 'night':
                self.keep_options(dict(nights=0))
            self.lens.set_selected([c[1:] for c in CHOICES].index(self.hint))

    def scanned(self, output):
        """The end of the scan, with None if there is none"""
        if output:
            self.review.saved(output)
        self.notice = 'Document saved' if output else 'No document saved'

    def stay(self):
        """As on stock: the screen stays on while the camera is open, and the app closes when nobody has used it for a while."""
        on = self.mode != 'idle' and not (self.pages and self.editor.get_visible())
        if on and not self.awake:
            self.awake = self.inhibit(self.window, Gtk.ApplicationInhibitFlags.IDLE, 'The camera is open') or -1
        elif not on and self.awake:
            if self.awake > 0:
                self.uninhibit(self.awake)
            self.awake = 0
        if on and self.mode == 'preview' and not self.timer and time.monotonic() - self.active > UNUSED:
            self.window.close()

    def display(self):
        self.stay()
        self.floating.set_visible(self.options['floating'] and self.mode in ('preview', 'processing', 'sweep'))
        self.floating.place()
        back = self.mode == 'preview' and self.camera != 'front' and self.capture_mode in ('photo', None)
        searching = back and not self.timer
        live = self.session and not self.session.fallback
        if self.scenes and self.mode != 'processing':      # what was seen lasts through a photo
            self.scenes.want(back and live and (self.optimizes() or self.pages and self.options['pages']))
        if self.pages:      # like the stock app, only where the scene detector sees text
            self.pages.wanted = (searching and live and self.options['pages'] and not self.scanning and not self.editor.get_visible()
                                 and (not self.scenes or self.scenes.off or self.scenes.scene == scene.TEXT))
            if self.finder.page and not self.pages.wanted:
                self.show_page(None)
        self.release()
        self.offer(self.session.advice if back and live and not self.timer else None)
        if back and live and self.scenes:
            self.expose(self.optimizes() and self.scenes.scene == scene.FLOWER and self.session.advice != 'Night')
        if live and self.options['group'] and self.session.group is True and self.mode == 'preview' and 'angle' not in self.options['kept']:
            # As on stock: a selfie of two or more gets wide, once. After that the angle is up to the user.
            self.session.group = 'done'
            if self.camera == 'front' and self.zoom_bar.zoom == photo_session.NARROW:
                self.zoom_bar.set(1)
        if self.tips:
            self.tips.want(bool(searching and live and self.options['tips'] and self.camera != 'macro' and not self.finder.page and not self.scanning
                                and not (self.pages and self.editor.get_visible()) and not self.code_bar.get_visible()))
        if self.palm:
            self.palm.wanted = (live and self.options['palm'] and self.mode == 'preview' and not self.timer and self.camera == 'front'
                                and self.capture_mode in ('photo', 'hdr', 'portrait', None))
        if self.voice:
            try:
                self.voice.want(bool(live and self.options['voice'] and self.mode in ('preview', 'processing') and not self.closing))
            except OSError as error:
                print('voice:', error, file=sys.stderr, flush=True)
                self.voice, self.notice = None, 'No voice control, a program for it is missing'
        if self.codes:
            self.codes.wanted = self.options['codes'] and searching
            if self.code_bar.get_visible() and (not self.codes.wanted or time.monotonic() > self.code_until):
                self.code_bar.set_visible(False)
        if self.mode in ('preview', 'sweep', 'processing'):
            frame = self.frame
            if frame and self.last != frame[0]:
                self.last, data = frame
                if isinstance(data, bytes):
                    try:
                        self.draw(data)
                    except (OSError, AttributeError, ValueError):
                        self.reset_tone()
                        self.halt('tone-error', 'Closing preview…')
                        return True
                for widget in (self.lens, self.other, self.zoom_bar, self.panel, self.ev_bar, self.blur_bar, self.food_bar):
                    widget.set_sensitive(self.mode == 'preview')
            if self.mode == 'processing':
                if self.session and 'received' in self.session.details:
                    self.light(False)
                if self.pulled:
                    self.shutter.set_label(str((self.gif or self.session).count))
                    if self.gif and self.gif.over:
                        self.end_hold()
                elif not self.scanning and getattr(self.session, 'proceed', bool)():
                    self.shot += 1
                    self.notice = 'Saving…'
                    self.go_on()
                return True
            if self.mode == 'sweep' and STITCHER:
                self.status.set_text(self.sweep.hint)
                if self.sweep.over:
                    self.halt('stitch', 'Finishing sweep…')
                return True
            if self.mode == 'sweep':
                count = len(self.sweep.frames)
                self.status.set_text(f'{count} / {panorama.LIMIT} · {self.sweep.hint}')
                if count == panorama.LIMIT or time.monotonic() - self.started >= 30:
                    self.halt('stitch', 'Finishing sweep…')
                return True
            if self.last is not None:
                fresh = self.fresh() and (self.session is None or self.session.ready or self.session.fallback)
                if self.capture_mode == 'portrait':
                    fresh = fresh and self.session.settled()
                self.shutter.set_sensitive(fresh)
                light = f'Flash {("off", "auto", "on")[self.flash()]}'
                hint = 'HDR · Hold still in good light' if self.capture_mode == 'hdr' else light
                if self.capture_mode == 'panorama':
                    hint = 'Touch Start, then turn slowly in one direction' if STITCHER else 'Turn slowly after Start'
                if self.capture_mode == 'pro':
                    hint = 'Focus distance is approximate · ' + light
                    if self.tone != pro.Tone():
                        hint = 'Pro tone active · ' + light
                if self.capture_mode == 'portrait':
                    hint = ('Stay 1 to 1.5 m away · Touch what should be sharp' if self.camera == 'main' else
                            'Look at the camera')
                if self.capture_mode == 'food':
                    hint = 'Touch the food · Drag the circle or its edge' if self.finder.circle else 'Hold still · Flash off'
                if self.camera == 'macro':
                    hint = 'Hold about 4 cm away in good light'
                if self.waits is False:
                    hint = 'Hold your camera still'
                if self.session and self.session.fallback:
                    hint += ' · Camera restarts for photo' + ', without filter and beauty' * (self.look() is not None)
                self.status.set_text((self.notice or hint) if fresh else 'Waiting for preview…')
        return True

    def finished(self, text, output=None):
        self.cancel()
        self.end_hold()
        self.light(False)
        again = output or not text and self.mode in ('stop', 'stitch')
        if self.mode == 'tone-error':
            text = 'Tone preview unavailable. Check libyuv.'
        self.preview.set_paintable(None)
        self.last = self.frame = None
        if self.finder:
            self.finder.texture = None
            self.finder.level.run(False)
        if not text:
            if self.mode == 'switch' and not self.closing and self.seen():
                self.open_preview()
                return
            if self.mode == 'stitch':       # this and the next were ordered, also if the window is gone by now
                if self.sweep.problem:
                    text = self.sweep.problem
                else:
                    self.mode = 'saving'
                    self.status.set_text('Joining photos…')
                    threading.Thread(target=self.worker, args=(True,)).start()
                    return
            if self.mode == 'shutter':
                self.mode = 'saving'
                self.status.set_text('Taking photo… Keep still')
                threading.Thread(target=self.worker, args=(True,)).start()
                return
        if STITCHER and self.sweep:
            self.sweep.close()
        self.sweep = None
        if self.hold:
            self.hold.run(False)
            self.where.run(False)
        self.mode = 'idle'
        self.shutter.set_label('Open camera')
        self.controls(True)
        if output:
            self.review.saved(output)
        else:
            self.review.set_visible(self.review.path is not None)
        self.status.set_text(text or 'Camera off')
        if self.closing:
            if self.pages:
                self.editor.leave()
            self.stay()         # display() may run once more when the application is gone
            self.window.close()
        elif again and self.seen():
            self.open_preview()
            self.notice = text


if __name__ == '__main__':
    raise SystemExit(Photo().run())
