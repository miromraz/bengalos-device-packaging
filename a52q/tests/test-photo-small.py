#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The last photo after a start, the big countdown, the space that stays free, the lamp in Macro, the shape of Portrait and what a code opens. Needs a display and ffmpeg."""
import ast
import json
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

own = tempfile.TemporaryDirectory()
os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = os.environ['XDG_RUNTIME_DIR'] = own.name
sys.path[:0] = [str(Path(__file__).resolve().parent.parent / part) for part in ('photos', 'recording')]
import a52_photo as photo
from gi.repository import Gdk, Gio, GLib, Graphene, Gsk, Gtk

Gtk.init()

# A second function of the same name, or a value kept under a function's name, silently takes its place.
for file in Path(photo.__file__).parent.glob('*.py'):
    for kind in (node for node in ast.walk(ast.parse(file.read_text())) if isinstance(node, ast.ClassDef)):
        names = [part.name for part in kind.body if isinstance(part, ast.FunctionDef) and not part.decorator_list]
        kept = {node.attr for node in ast.walk(kind) if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and getattr(node.value, 'id', '') == 'self'}
        assert len(set(names)) == len(names) and not kept & set(names), (file.name, kind.name, kept & set(names), [name for name in names if names.count(name) > 1])


def wait(done, seconds=10):
    until = time.monotonic() + seconds
    while not done() and time.monotonic() < until:
        GLib.MainContext.default().iteration(False)
        time.sleep(.005)
    assert done()


def pixels(texture):
    data = Gdk.TextureDownloader.new(texture)
    data.set_format(Gdk.MemoryFormat.R8G8B8A8)
    raw, stride = data.download_bytes()
    return raw.get_data(), stride


with tempfile.TemporaryDirectory() as work:
    work = Path(work)
    stills, clips = work / 'photos', work / 'videos'
    photo.pictures, photo.videos = lambda: stills, lambda: clips
    assert photo.newest() is None
    last = photo.Last()
    last.look()
    time.sleep(.2)
    wait(lambda: not GLib.MainContext.default().pending())
    assert last.path is None and not last.get_visible()
    stills.mkdir(), clips.mkdir()
    names = [stills / 'A52-main-photo-1.jpg', clips / 'A52-2.mp4', stills / 'other.jpg', stills / 'A52-half.part']
    for name, kind in zip(names, (['-frames:v', '1'], ['-t', '0.2', '-pix_fmt', 'yuv420p'], ['-frames:v', '1'], ['-frames:v', '1', '-f', 'mjpeg'])):
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'color={"red" if name == names[1] else "blue"}:s=320x180:r=10', *kind, name], check=True)
    for age, name in enumerate(reversed(names)):
        os.utime(name, (1e9 + 10 * age, 1e9 + 10 * age))
    os.utime(names[1], (2e9, 2e9))
    assert photo.newest() == names[1]
    last.look()
    wait(lambda: last.get_child() == last.small)
    raw, _ = pixels(last.small.get_paintable())
    assert last.path == names[1] and last.get_visible() and last.viewer == 'Livi' and raw[0] > 200 > 60 > raw[2], raw[:4]
    assert last.small.get_paintable().get_width() == last.small.get_paintable().get_height() == 224
    names[1].unlink()
    last.look()
    wait(lambda: last.path == names[0])
    wait(lambda: pixels(last.small.get_paintable())[0][2] > 200)
    last.found(names[1], names[2])              # an answer from before the last photo does not count
    assert last.path == names[0]
    for name in names:
        name.unlink(missing_ok=True)
    last.look()
    wait(lambda: last.path is None)
    assert not last.get_visible()

    # 4624 x 3468 counts as 6.7 MB, and 500 MiB stay free
    app = SimpleNamespace(camera='main', capture_mode='photo', options=dict(shape='3:4', flash=2), notice=None, mode='preview', shines=False, lamp=False, gif=None)
    real = os.statvfs
    for free, fit in ((0, 0), (photo.SPARE, 0), (photo.SPARE + 6_840_320 * 3 - 1, 2), (photo.SPARE + 6_840_320 * 3, 3)):
        os.statvfs = lambda _path: SimpleNamespace(f_bavail=free, f_frsize=1)
        app.room = lambda: photo.Photo.room(app)
        assert app.room() == fit, (free, app.room())
        assert photo.Photo.crammed(app) == (fit == 0)
    os.statvfs = real
    assert app.notice == 'Not enough storage space'

    photo.LAMP = work / 'lamp'
    app.weak = None
    for app.camera, app.options['flash'], app.mode, light in (('main', 2, 'preview', None), ('macro', 1, 'preview', None), ('macro', 2, 'preview', '8'),
                                                              ('macro', 2, 'processing', '8'), ('macro', 2, 'idle', '0'), ('macro', 2, 'preview', '8'), ('main', 2, 'preview', '0')):
        photo.Photo.shine(app)
        assert (photo.LAMP.read_text() if photo.LAMP.exists() else None) == light, (app.camera, app.mode)
    app.camera, app.weak = 'macro', 'Battery too low to use flash'
    photo.Photo.shine(app)
    assert photo.LAMP.read_text() == '0' and not app.shines

    # What is set in Pro comes back, and what makes no sense is left out
    def by_hand():
        app = SimpleNamespace(pickers=[(Gtk.DropDown.new_from_strings([str(v) for v in values]), None) for values in (photo.pro.SPEEDS + (0,), photo.pro.ISO + (0,), (0, 1, 2))],
                              temps=(None, 2800, 5500), auto_focus=Gtk.ToggleButton(active=True), near=Gtk.Scale.new_with_range(0, 0, 10, .1),
                              bias=Gtk.DropDown.new_from_strings([str(v) for v in photo.pro.EV]), tone=photo.pro.Tone(), select_level=lambda: None)
        for (picker, _), place in zip(app.pickers, (len(photo.pro.SPEEDS), len(photo.pro.ISO), 0)):
            picker.set_selected(place)
        app.bias.set_selected(20)
        app.by_hand = lambda: photo.Photo.by_hand(app)
        return app
    usual = photo.Photo.by_pro(by_hand())
    assert usual == dict(shutter=None, iso=None, kelvin=None, focus=None, ev=0, tone=dict.fromkeys(photo.pro.TONE_FIELDS, 0)), usual
    for kept, same in ((dict(shutter='1/60', iso=400, kelvin=5500, focus=0, ev=-.7, tone=dict(usual['tone'], tint=-3)), True), (usual, True), ({}, False),
                       (dict(shutter='1/61', iso='400', kelvin=1, focus='near', ev=9, tone=dict(tint=99)), False), (dict(tone=dict(other=1)), False)):
        app = by_hand()
        photo.Photo.set_pro(app, json.loads(json.dumps(kept)))
        assert photo.Photo.by_pro(app) == (kept if same else usual), (kept, photo.Photo.by_pro(app))

    # Portrait's guide: each answer stays for a second
    app = SimpleNamespace(guide=Gtk.Label(), guided=0, flash=lambda: 0)
    def guide(state, later=2):
        app.guided -= later
        photo.Photo.lead(app, state)
        return app.guide.get_visible() and app.guide.get_label(), app.guide.has_css_class('ready')
    assert guide(None) == (False, False) and guide(0) == ('Ready', True) and guide(1, 0) == ('Ready', True)
    assert guide(1) == ('Stay within 1-1.5 m of subject.', False) and guide(31)[0].startswith('Lens blocked') and not guide(None)[0]
    app.flash = lambda: 2
    assert guide(31) == ('Ready', True) and guide(41) == ('Find a face.', False)

    # The small keys turn with the phone, in their places, and the menu behind one of them stays upright
    css, wrong = Gtk.CssProvider(), []
    css.connect('parsing-error', lambda _css, _section, error: wrong.append(error.message))
    css.load_from_string(photo.STYLE)
    assert not wrong, wrong
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, 600)
    bar, menu = photo.finder.ZoomBar(lambda _zoom: None, lambda _zoom: None), Gtk.MenuButton(icon_name='open-menu-symbolic', popover=Gtk.Popover(child=Gtk.Label(label='text')))
    bar.set_visible(True)
    bar.set(1)
    for widget in (bar, menu.get_first_child()):
        widget.add_css_class('turns')
    keys = Gtk.Box()
    keys.append(bar)
    keys.append(menu)
    window = Gtk.Window(child=keys)
    window.present()
    menu.popup()

    def angle(widget):
        while not isinstance(widget, (Gtk.Label, Gtk.Image)):
            widget = widget.get_first_child()
        _, moved = widget.compute_transform(widget.get_parent())
        return round(math.degrees(math.atan2(moved.get_value(0, 1), moved.get_value(0, 0)))) % 360
    wait(lambda: bar.keys[1].get_width())
    sizes = [key.get_width() for key in bar.keys]
    for turn in 0, 90, 180, 270:
        window.add_css_class(f'turn{turn}')
        wait(lambda: [angle(widget) for widget in (bar.keys[1], menu, menu.get_popover().get_child())] == [-turn % 360, -turn % 360, 0])
        assert [key.get_width() for key in bar.keys] == sizes
        window.remove_css_class(f'turn{turn}')
    window.destroy()

    # The floating shutter goes away on the fixed one, and only there. A push up on that one brings it back.
    kept = dict(floating=True, at=[.1, .1])
    app = SimpleNamespace(shutter=Gtk.Button(valign=Gtk.Align.END, halign=Gtk.Align.CENTER), keep_options=kept.update, options=kept, mode='preview', pulled=False, locked=False, recorder=None)
    app.shutter.set_size_request(192, 56)
    app.floating = photo.Floating([.1, .1], None)
    app.floating.set_visible(True)
    over = Gtk.Overlay(child=app.shutter)
    over.add_overlay(app.floating)
    window = Gtk.Window(child=over, default_width=360, default_height=640)
    window.present()
    for at, gone in ([.1, .1], False), ([.5, .8], False), ([.5, 1], True):
        wait(lambda: app.floating.get_width() and over.get_height() > 400)
        app.floating.at = at
        app.floating.place()
        wait(lambda: abs(app.floating.compute_bounds(over)[1].origin.y - at[1] * app.floating.room()[1]) < 2)
        photo.Photo.dropped(app, at)
        assert kept['at'] == app.floating.at == (None if gone else at), (at, kept)
    app.dropped = lambda at: photo.Photo.dropped(app, at)
    claimed = []
    pull = SimpleNamespace(get_start_point=lambda: (True, 96, 28), set_state=claimed.append)
    photo.Photo.pull(app, pull, 0, 10 - photo.PULL)
    photo.Photo.let_go(app)
    assert not claimed and not app.floating.at
    for y in -photo.PULL - 1, -300:
        photo.Photo.pull(app, pull, 20, y)
    at, there = app.shutter.compute_point(over, photo.Graphene.Point().init(0, 0))[1], lambda: app.floating.compute_bounds(over)[1].get_center()
    wait(lambda: abs(there().y - (at.y + 28 - 300)) < 2)
    assert abs(there().x - (at.x + 96 + 20)) < 2 and claimed and not kept['at']
    app.burst = lambda: claimed.append('burst')
    for y in -20, 200, -300:        # back towards the start it still has the finger, and there is no burst
        photo.Photo.pull(app, pull, 20, y)
        wait(lambda: abs(there().y - min(at.y + 28 + y, over.get_height() - 32)) < 2)
    assert 'burst' not in claimed
    photo.Photo.let_go(app)
    assert kept['at'] == app.floating.at and .5 < kept['at'][0] < .7, kept
    photo.Photo.dropped(app, [.5, 1])
    app.floating.set_visible(False)
    photo.Photo.pull(app, pull, 20, -300)
    photo.Photo.let_go(app)
    assert kept['at'] == app.floating.at and .5 < kept['at'][0] < .7, kept      # not where it lay before
    app.floating.set_visible(True)
    wait(lambda: app.floating.get_width() and abs(there().y - (at.y + 28 - 300)) < 2)
    before = there()
    app.floating.drag(SimpleNamespace(get_start_point=lambda: (True, 10, 20), set_state=claimed.append), -50, 30)
    wait(lambda: abs(there().x - before.x + 50) < 2 and abs(there().y - before.y - 30) < 2)      # with the finger, no jump
    del claimed[:]
    app.burst = lambda: False
    photo.Photo.pull(app, pull, 0, -300)        # it is out already
    assert not claimed
    window.destroy()

    # The watermark: each part by itself
    app = SimpleNamespace(options=dict(marks=0, words='', date=2, clock=1, corner=0, high=False, serif=False, mirror=False, hdr=True), session=SimpleNamespace(), capture_mode='photo', where=None,
                          hold=SimpleNamespace(turn=0), turned=0, finder=None, beauty=None, scenes=None, palm=None, tips=None,
                          window=SimpleNamespace(add_css_class=lambda _: None, remove_css_class=lambda _: None))
    app.keep_options, app.pose, app.marked, app.sample = app.options.update, lambda: photo.Photo.pose(app), lambda: photo.Photo.marked(app), Gtk.Picture()
    app.pose()
    app.show_mark = lambda: photo.Photo.show_mark(app)
    app.lens, app.faces, app.option_keys, app.words = Gtk.DropDown.new_from_strings([label for label, *_ in photo.CHOICES]), (), {('flash', value): Gtk.Button() for value in (0, 1, 2)}, Gtk.Entry()
    app.menu, app.flashes, app.window.get_height = Gtk.ScrolledWindow(), lambda *_: (), lambda: 640
    app.show_options = lambda: photo.Photo.show_options(app)
    app.show_options()
    assert not app.sample.get_visible()
    assert app.session.mark is None
    before = None
    for part, on, lines in (4, True, [False, '%-I:%M %p']), (2, True, [False, '%Y.%m.%d %-I:%M %p']), (1, True, [photo.mark.NAME, '%Y.%m.%d %-I:%M %p']), (4, False, [photo.mark.NAME, '%Y.%m.%d']):
        photo.Photo.choose_mark(app, SimpleNamespace(get_active=lambda: on), part)
        assert [v or False for v in app.session.mark[:2]] == lines, app.session.mark
        assert app.sample.get_visible() and app.sample.get_paintable() not in (None, before)
        before = app.sample.get_paintable()

    # Seconds left of a long exposure
    shown, app = [], SimpleNamespace(ends=time.monotonic() + 1.3, finder=photo.finder.Finder(), shutter=Gtk.Button())
    app.show_count = lambda left: (shown.append(left), setattr(app.finder, 'count', left))
    while len(shown) < 2:
        photo.Photo.wait_out(app, False)
        time.sleep(.05)
    app.ends = 1        # longer than thought
    photo.Photo.wait_out(app, False)
    assert shown == [2, 1] and app.shutter.get_label() == '1 s'
    photo.Photo.wait_out(app, True)
    assert shown == [2, 1, 0] and app.shutter.get_label() == 'Saving…' and not app.ends

    # A filter of one's own gets another name, and keeps it on both sides
    photo.filters.OWN = work / 'filters'
    photo.filters.OWN.mkdir()
    photo.filters.file('Filter 1').write_bytes(b'one')
    photo.filters.file('Filter 2').write_bytes(b'two')
    listed = ['None', 'Warm', 'Filter 1', 'Filter 2']
    app = SimpleNamespace(options=dict(filter='Filter 1', other=dict(filter='Filter 1')), filter_names=[None, *listed[1:]], filter=Gtk.DropDown.new_from_strings(listed),
                          title=Gtk.Entry(), no_filter=Gtk.Button(), notice=None)
    app.name_filter, app.keep_options, app.keep_order = lambda: photo.Photo.name_filter(app), app.options.update, lambda names: photo.Photo.keep_order(app, names)
    photo.filters.arrange(['Filter 1', 'Warm', 'Filter 2'])
    app.filter.set_selected(2)
    app.filter.connect('notify::selected', lambda *_: (app.options.update(filter=app.filter_names[app.filter.get_selected()]), app.name_filter()))

    def rename(text):
        app.notice = None
        app.title.set_text(text)
        photo.Photo.rename_filter(app)
        return app.notice, app.title.get_text(), [app.filter.get_model().get_string(n) for n in range(app.filter.get_model().get_n_items())], app.options['filter']

    assert rename(' ../Sea  side ') == (None, 'Sea side', ['None', 'Warm', 'Sea side', 'Filter 2'], 'Sea side') and app.options['other']['filter'] == 'Sea side', rename('')
    assert app.filter_names == [None, 'Warm', 'Sea side', 'Filter 2'] and app.filter.get_selected() == 2 and app.title.get_visible()
    assert sorted((path.name, path.read_bytes()) for path in photo.filters.OWN.glob('*.png')) == [('Filter 2.png', b'two'), ('Sea side.png', b'one')]
    assert (photo.filters.OWN / 'order').read_text().split('\n') == ['Warm', 'Sea side', 'Filter 2']
    for taken in 'Warm', 'Filter 2', 'None', 'Classic':
        assert rename(taken)[:2] == ('This name is taken', 'Sea side')
    assert rename(' . ')[:2] == ('A filter needs a name', 'Sea side') and rename('Sea side')[:2] == (None, 'Sea side')
    app.filter.set_selected(1)
    assert not app.title.get_visible() and not app.no_filter.get_visible() and rename('Cold')[3] == 'Warm' and len(list(photo.filters.OWN.glob('*.png'))) == 2
    app.options['other']['filter'] = 'Filter 2'
    photo.Photo.delete_filter(app, 'Filter 2')
    assert app.filter_names == [None, 'Warm', 'Sea side'] and not app.options['other']['filter'] and not photo.filters.file('Filter 2').exists()
    assert (photo.filters.OWN / 'order').read_text().split('\n') == ['Warm', 'Sea side']

    # The list of filters asks for its small pictures only while it is open, and marks the chosen one
    app = SimpleNamespace(options=dict(strength=7), filter_names=[None, 'Warm', 'Sea side'], filter=Gtk.DropDown.new_from_strings(['None', 'Warm', 'Sea side']),
                          samples=photo.filters.Samples(None), finder=SimpleNamespace(mirror=True))
    app.filter.set_list_factory(photo.Photo.sampled(app))
    app.filter.set_selected(1)
    window = Gtk.Window(child=app.filter)
    window.present()
    photo.Photo.want_samples(app)
    assert not app.samples.wanted
    wait(app.filter.get_mapped)
    app.filter.get_first_child().set_active(True)
    wait(lambda: photo.Photo.want_samples(app) or app.samples.wanted)
    assert app.samples.wanted == (None, 'Warm', 'Sea side') and app.samples.level == 7
    assert [row.get_child().get_last_child().get_opacity() for row in app.rows] == [0, 1, 0]
    lying = b''.join(bytes(pixel) for pixel in ([(255, 0, 0, 255)] * 48 + [(0, 0, 255, 255)] * 48) * 72)
    photo.Photo.show_samples(app, {None: lying, 'Warm': lying, 'gone': lying})
    look, text, _ = app.rows[1].get_child()
    assert text.get_text() == 'Warm' and look.get_paintable() is app.tiny['Warm'] and app.tiny['Warm'].mirror and app.tiny['Warm'].texture and not app.tiny['Sea side'].texture
    wait(lambda: look.get_width() == 42 and look.get_height() == 56)
    app.filter.get_first_child().set_active(False)
    wait(lambda: photo.Photo.want_samples(app) or not app.samples.wanted)
    window.destroy()

    # The row of modes: a swipe goes along it, the last key shows a mode from the list, and a touch moves no mark by itself
    asked = []
    row = photo.finder.Modes(asked.append, photo.ROW, 'Photo')
    marks = lambda: ''.join('x' if key.get_active() else '.' for key in row.keys) + row.keys[-1].get_label()
    row.keys[0].emit('clicked')
    assert asked == ['Portrait'] and marks() == '.x..More', (asked, marks())
    row.next(1), row.next(-1)
    row.set('Night')
    assert marks() == '...xNight'
    row.next(1), row.next(-1)
    row.fill(['Portrait', 'Photo'])
    row.next(-1)
    row.set('Portrait')
    row.next(-1)
    assert asked == ['Portrait', 'Video', 'Portrait', 'Video', 'Photo'] and marks() == 'x..More', asked
    window = Gtk.Window(child=row, default_width=200)
    window.present()
    row.fill(['Portrait', 'Photo', 'Video', 'Night', 'Panorama'])
    way = row.get_hadjustment()
    wait(lambda: way.get_upper() > way.get_page_size() > 100)
    for name, low, high in ('Portrait', 0, 1), ('Panorama', 100, 999):      # a row that is too wide follows the mode
        row.set(name)
        assert low <= way.get_value() < high, (name, way.get_value())
    window.destroy()
    photo.CHOICES, choices = (('', 'main', 'photo'), ('', 'front', 'photo'), ('', 'main', 'portrait'), ('', 'wide', None), ('', 'macro', None), ('', 'main', 'hdr'), ('', 'main', 'pro')), photo.CHOICES
    app = SimpleNamespace(lens=Gtk.DropDown.new_from_strings(['x'] * 7), mode='preview', options=dict(selfie=True, full=[], row=['HDR', 'Gone', 'Video', 'Photo', 'HDR']),
                          mode_bar=row, mode_name=photo.Photo.mode_name, video=None)
    app.usual = lambda side: photo.Photo.usual(app, side)
    named = [photo.Photo.mode_name(*choice[1:]) for choice in photo.CHOICES]
    assert named == ['Photo', 'Photo', 'Portrait', 'Photo', 'Macro', 'HDR', 'Pro'], named
    app.modes = lambda: photo.Photo.modes(app)
    assert app.modes() == ['Portrait', 'Photo', 'Macro', 'HDR', 'Pro'] and photo.Photo.in_row(app) == ['HDR', 'Photo']
    app.video = True
    assert app.modes()[:3] == ['Portrait', 'Photo', 'Video'] and photo.Photo.in_row(app) == ['HDR', 'Video', 'Photo']
    for side, name, place in (True, 'Photo', 1), (False, 'Photo', 0), (True, 'Portrait', 2), (False, 'Macro', 4), (True, 'HDR', 5):
        app.lens.set_selected(6)
        app.options['selfie'] = side
        row.set('Pro')
        photo.Photo.pick(app, name)
        assert app.lens.get_selected() == place
    # 64 and 32 MP belong to a side and outlive other modes
    photo.CHOICES = (('', 'main', 'photo'), ('', 'front', 'photo'), ('', 'main', None), ('', 'front', None), ('', 'main', 'night'), ('', 'front', 'night'), ('', 'wide', None))
    for full, at, other in ([], 0, 1), (['front'], 0, 3), (['main'], 3, 2), ([], 4, 5), (['main'], 1, 2), (['main'], 6, 1), ([], 2, 1):
        app.options['full'] = full
        app.lens.set_selected(at)
        photo.Photo.turn_around(app)
        assert app.lens.get_selected() == other, (full, at, other, app.lens.get_selected())
    for keep, last, full, first, place in ((False, ['main', 'night'], [], None, 0), (False, ['main', 'night'], ['main'], None, 2), (True, ['main', 'night'], ['main'], None, 4),
                                           (True, ['front', None], [], None, 1), (True, ['front', None], ['front'], None, 3), (True, None, [], None, 0),
                                           (True, ['main', 'gone'], [], None, 0), (False, None, ['main'], ('front', 'photo'), 1), (True, ['wide', None], ['main'], None, 6)):
        app.options.update(keep=keep, last=last, full=full)
        app.first = first
        assert photo.Photo.first_choice(app) == place, (keep, last, full, first, photo.Photo.first_choice(app))
    photo.CHOICES = choices

    # A list whose rows a finger moves, and what it does to the two that have one
    made = []
    window = photo.finder.Order(None, 'Order', 'abcde', made.append)
    window.present()
    wait(lambda: window.rows.get_height() >= 5 * 36)
    step = window.rows.get_height() / 5
    written = lambda: ''.join(row.get_label() for row in window.rows)
    for start, *way, after in (.5, 1.2, 2.5, 'bcade'), (4.5, 3.4, -2, 'ebcad'), (1.5, 99, 'ecadb'), (2.5, 2.9, 'ecadb'):
        window.grab(start * step)
        assert [row.has_css_class('held') for row in window.rows].index(True) == int(start)
        for y in way:
            window.move(y * step)
        window.grab(None)
        window.move(0)      # without a finger
        assert ''.join(window.names) == written() == after and not any(row.has_css_class('held') for row in window.rows), (written(), after)
    window.destroy()

    before, photo.filters.OWN = photo.filters.OWN, work / 'ordered'
    photo.filters.OWN.mkdir()
    for name in 'Sea', 'Filter 1', 'Filter 2':
        (photo.filters.OWN / f'{name}.png').touch()
    usual = photo.filters.names()
    assert usual[-3:] == ['Sea', 'Filter 1', 'Filter 2']
    photo.filters.arrange(['Filter 2', *usual[:-2]])
    assert photo.filters.names() == ['Filter 2', *usual[:-1]], photo.filters.names()       # one it does not know comes last
    changed = []
    app = SimpleNamespace(filter_names=[None, *photo.filters.names()], options=dict(filter='Sea'), window=None, menu=Gtk.Label(),
                          filter=Gtk.DropDown.new_from_strings(['None', *photo.filters.names()]), choose_filter=lambda *_: changed.append(1), video=None,
                          new_filter=Gtk.Button(sensitive=False), keep_order=lambda names: photo.Photo.keep_order(app, names))
    same = app.filter_names
    popover = Gtk.Popover(child=app.menu)
    app.filter.set_selected(same.index('Sea'))
    app.filter.connect('notify::selected', app.choose_filter)
    asked, photo.finder.Order = photo.finder.Order, lambda parent, title, names, done, note='': SimpleNamespace(present=lambda: done(names[::-1]))
    listed = list(same)
    photo.Photo.order_filters(app)
    assert same == listed           # not while one is being made
    app.new_filter.set_sensitive(True)
    full, photo.filters.OWN = photo.filters.OWN, photo.filters.OWN / 'Sea.png/none'
    photo.Photo.order_filters(app)
    assert same == listed and app.notice.startswith('Order not kept: '), app.notice
    photo.filters.OWN = full
    photo.Photo.order_filters(app)
    assert photo.filters.names() == same[1:] and same[1] == 'Filter 1' and not changed, same
    order = (full / 'order').read_bytes()
    (full / 'order').write_bytes(order + b'\n\xc4')        # damaged
    assert sorted(photo.filters.names()) == sorted(same[1:])
    (full / 'order').write_bytes(order)
    assert app.filter.get_selected_item().get_string() == 'Sea' and same is app.filter_names
    app.options['row'], app.keep_options, app.mode_bar = ['Photo'], app.options.update, SimpleNamespace(fill=made.append)
    app.in_row, app.modes = lambda: app.options['row'], lambda: ['Portrait', 'Photo', 'Night']
    photo.Photo.order_modes(app)
    assert app.options['row'] == made[-1] == ['Night', 'Portrait'], app.options['row']
    app.modes = lambda: ['Portrait', 'Photo', 'Video', 'Night']     # Video's only key
    assert photo.Photo.in_row(app) == ['Night', 'Portrait', 'Video']
    app.options['row'] = ['Video', 'Photo', 'gone', 'Photo']
    assert photo.Photo.in_row(app) == ['Video', 'Photo']

    # Two of them, as above the lock screen: each keeps only what it changed
    before, photo.OPTIONS = photo.OPTIONS, work / 'options/two.json'
    one, two = (SimpleNamespace(options=dict(shape='3:4', grid=False, timer=0), sound=True) for _ in range(2))
    def kept_by(app, **changed):
        photo.Photo.keep_options(app, changed)
        return photo.kept_before()
    assert kept_by(one, timer=2) == dict(shape='3:4', grid=False, timer=2)
    assert kept_by(two, grid=True) == dict(shape='3:4', grid=True, timer=2) == kept_by(one, timer=2)
    ends = [threading.Thread(target=lambda app, name: [kept_by(app, **{name: n}) for n in range(200)], args=(app, name)) for app, name in ((one, 'a'), (two, 'b'))]
    [end.start() for end in ends], [end.join() for end in ends]
    assert photo.kept_before() == dict(shape='3:4', grid=True, timer=2, a=199, b=199), photo.kept_before()
    photo.OPTIONS.write_text('{"shape": "3:4", "timer": 0, "grid": true, "other": null}')      # damaged, but it has to start
    photo.Photo()
    photo.OPTIONS.write_text('{"shape": "round", "grid')
    one.sound = False       # as after a start with that
    assert kept_by(one, grid=True) == one.options
    photo.OPTIONS = before
    photo.finder.Order, photo.filters.OWN = asked, before

    # A tip comes once, the one for the selfie angle after the fifth and the tenth photo, until the angle is kept
    app = SimpleNamespace(options=dict(told={}, kept=[]), notice=None, camera='front', selfies=0, shot=1, newest=0, scanning=None, session=None,
                          wide=lambda: True, go_on=lambda: None, review=SimpleNamespace(saved=lambda path: None))
    app.keep_options, app.mention = app.options.update, lambda tip: photo.Photo.mention(app, tip)
    heard = []
    for n in range(12):
        photo.Photo.saved(app, work / 'photo.jpg')
        heard += [n + 1] * ('angle' in app.notice)
    photo.Photo.saved(app, work / 'clip.mp4')
    assert heard == [5, 10] and 'down for a burst' in app.notice and app.options['told'] == dict(angle=2, burst=1), (heard, app.options)
    photo.Photo.saved(app, work / 'clip.mp4')
    assert app.notice.startswith('Saved in')
    app.selfies, app.options['kept'] = 4, ['angle']
    photo.Photo.saved(app, work / 'photo.jpg')
    assert app.selfies == 4

    # Front and the back each have their own shape, timer, flash and filter
    photo.filters.names = lambda: ['Warm']
    keys = {(name, value): Gtk.CheckButton() for name, values in dict(shape=photo.photo_session.SHAPES, timer=photo.TIMERS, flash=(0, 1, 2)).items() for value in values}
    for (name, _), key in keys.items():
        key.set_group(next(k for (other, _), k in keys.items() if other == name) if key != next(k for (other, _), k in keys.items() if other == name) else None)
    app = SimpleNamespace(options=dict(photo.one_side(dict(shape='1:1', timer=5, flash=7, filter='Warm', strength=3), True), selfie=False, other=photo.one_side({}), grid=True),
                          filter_names=[None, 'Warm'], filter=Gtk.DropDown.new_from_strings(['None', 'Warm']), strong=Gtk.Scale.new_with_range(0, 0, 10, 1), option_keys=keys)
    app.keep_options = app.options.update
    back = {name: app.options[name] for name in app.options['other']}
    assert back == dict(shape='1:1', timer=5, flash=2, filter='Warm', strength=3)
    photo.Photo.change_side(app, False)
    assert app.options['shape'] == '1:1'
    photo.Photo.change_side(app, True)
    assert app.options == dict(shape='3:4', timer=0, flash=0, filter=None, strength=10, selfie=True, other=back, grid=True)
    assert keys['shape', '3:4'].get_active() and keys['flash', 0].get_active() and app.filter.get_selected() == 0 and app.strong.get_value() == 10
    app.options.update(shape='Full')
    photo.Photo.change_side(app, False)
    assert {name: app.options[name] for name in back} == back and app.options['other']['shape'] == 'Full'
    assert keys['shape', '1:1'].get_active() and keys['timer', 5].get_active() and app.filter.get_selected() == 1 and app.strong.get_value() == 3
    app.filter_names[1:], app.options['other']['filter'] = ['Cold'], 'Warm'     # deleted meanwhile
    photo.Photo.change_side(app, True)
    assert app.options['filter'] is None and app.options['shape'] == 'Full'

finder = photo.finder.Finder(size=(1440, 1080))
finder.show(Gdk.MemoryTexture.new(4, 4, Gdk.MemoryFormat.R8G8B8A8, GLib.Bytes.new(bytes([60, 60, 60, 255]) * 16), 16))
draw = Gsk.CairoRenderer()
draw.realize_for_display(Gdk.Display.get_default())


def box(count, since, turn=0):
    """Where the white of the number is: left, top, right, bottom"""
    finder.count, finder.since, finder.turn = count, time.monotonic() - since, turn
    snapshot = Gtk.Snapshot()
    finder.snapshot(snapshot, 360, 480)
    raw, stride = pixels(draw.render_texture(snapshot.to_node(), Graphene.Rect().init(0, 0, 360, 480)))
    white = [(x, y) for y in range(200) for x in range(360) if raw[y * stride + 4 * x] > 200]
    return white and [f(p[k] for p in white) for f, k in ((min, 0), (min, 1), (max, 0), (max, 1))]


assert not box(0, .5) and not box(3, 1.1)
left, top, right, bottom = box(3, .5)
assert 45 < bottom - top < 56 and abs(left + right - 360) < 6 and abs(top + bottom - 136) < 6, (left, top, right, bottom)
left, top, right, bottom = box(10, .5)
assert 60 < right - left < 90 and abs(left + right - 360) < 6
small = box(3, .05)
assert small[3] - small[1] < 40
left, top, right, bottom = box(10, .5, 90)
assert 60 < bottom - top < 90 and 45 < right - left < 56

# The keys at the top show the setting and go on to the next one; a setting that does not count has no key
app = SimpleNamespace(lens=Gtk.DropDown.new_from_strings([label for label, *_ in photo.CHOICES]), options=dict(flash=1, timer=0, shape='3:4'), weak=None, by_hand=lambda: (None, None))
for name in 'lights_up', 'flashes', 'advance':
    setattr(app, name, getattr(photo.Photo, name).__get__(app))
app.option_keys = {(name, value): SimpleNamespace(set_active=lambda _, name=name, value=value: app.options.update({name: value}))
                   for name, values in dict(flash=(0, 1, 2), timer=photo.TIMERS, shape=photo.photo_session.SHAPES).items() for value in values}
photo.Photo.quick(app)


def at_the_top(name, place):
    app.lens.set_selected([choice[1:] for choice in photo.CHOICES].index(place))
    photo.Photo.show_quick(app)
    key, text = app.fast[name]
    return text.get_text() if key.get_visible() else None


for place, steps in {('main', 'photo'): ('Auto', 'On', 'Off', 'Auto'), ('macro', None): ('Off', 'On', 'Off')}.items():
    for step in steps:
        assert at_the_top('flash', place) == step, (place, step, at_the_top('flash', place))
        app.fast['flash'][0].emit('clicked')
    app.options['flash'] = 1
# A low or cold battery leaves no flash, and says so once
app.warned, app.notice, app.mode, app.camera, app.capture_mode, photo.BATTERY = None, None, 'idle', 'main', 'photo', Path(own.name) / 'battery'
app.poor, app.lamp, app.status = {}, False, Gtk.Label()
app.lamp_key = SimpleNamespace(set_active=lambda on: setattr(app, 'lamp', on))
photo.Photo.spare(app)
assert app.weak is None
photo.BATTERY.mkdir()
LOW, COLD = 'Battery too low to use flash', 'Phone too cold to use flash'


def battery(**now):
    for name, value in now.items():
        (photo.BATTERY / name).write_text(value)
    return photo.Photo.spare(app) and app.weak, app.notice


assert battery(capacity='16\n', temp='250\n') == (None, None)
assert battery(capacity='15\n') == (LOW, None) and at_the_top('flash', ('main', 'photo')) is None and not photo.Photo.flash(app)       # the camera still opens: not yet told
app.mode, app.options['flash'] = 'preview', 0
assert battery() == (LOW, None)
app.options['flash'], app.camera = 1, 'wide'        # no flash there anyway
assert battery() == (LOW, None)
app.camera = 'main'
assert photo.Photo.spare(app, False) and app.notice is None     # before a photo: that one's own words come now
assert battery() == (LOW, LOW)
app.notice = 'Saved'
assert battery(capacity='14\n') == (LOW, 'Saved')        # once
app.notice = LOW
assert battery(capacity='16\n') == (None, None) and at_the_top('flash', ('main', 'photo')) == 'Auto' and photo.Photo.flash(app) == 1
assert battery(temp='-50\n') == (COLD, COLD)
assert battery(temp='?', capacity='15\n') == (LOW, LOW) and battery(capacity='90\n') == (COLD, COLD)       # one of them cannot be read: what was known counts
assert battery(temp='-49\n') == (None, None)
app.poor, app.lamp, app.mode = {}, True, 'processing'      # in a clip
(photo.BATTERY / 'temp').unlink()
assert battery(capacity='15\n') == (LOW, None) and not app.lamp and app.status.get_text() == LOW
app.weak, app.notice, app.mode = None, None, 'idle'
assert at_the_top('flash', ('main', 'night')) is None and at_the_top('timer', ('main', 'night')) == 'Off'
for name, values in ('timer', [f'{value} s' if value else 'Off' for value in photo.TIMERS]), ('shape', list(photo.photo_session.SHAPES)):
    first = values.index(at_the_top(name, ('main', 'photo')))
    for step in range(len(values) + 1):
        assert at_the_top(name, ('main', 'photo')) == values[(first + step) % len(values)], (name, step)
        app.fast[name][0].emit('clicked')

# Portrait's own picture is upright, and a square photo has its middle: red above, blue below are left out
rows = [[200, 0, 0]] * 60 + [[0, 200, 0]] * 360 + [[0, 0, 200]] * 60
finder.count, finder.size = 0, (1080, 1080)
finder.show(Gdk.MemoryTexture.new(360, 480, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(b''.join(bytes(row) * 360 for row in rows)), 1080), None, True)
snapshot = Gtk.Snapshot()
finder.snapshot(snapshot, 360, 360)
raw, stride = pixels(draw.render_texture(snapshot.to_node(), Graphene.Rect().init(0, 0, 360, 360)))
assert [list(raw[y * stride + 720:y * stride + 723]) for y in (2, 180, 357)] == [[0, 200, 0]] * 3
draw.unrealize()

# A code is handed to the app that takes its kind of link, and only then there is a button
home = Path(own.name)
(home / 'applications').mkdir()
(home / 'taker').write_text(f'#!/bin/sh\nprintf %s "$1" > {home}/part; mv {home}/part {home}/got\n')
(home / 'taker').chmod(0o700)
(home / 'applications/taker.desktop').write_text(f'[Desktop Entry]\nType=Application\nName=Taker\nExec={home}/taker %u\n')
(home / 'mimeapps.list').write_text('[Default Applications]\n' + ''.join(f'{kind}=taker.desktop\n' for kind in ('x-scheme-handler/sms', 'x-scheme-handler/wifi', 'text/calendar', 'text/vcard')))
app = SimpleNamespace(code=Gtk.Label(), visit=Gtk.Button(), code_bar=Gtk.Box(), window=Gtk.Window(), used=('', 0),
                      code_more=Gtk.ToggleButton(), code_rest=Gtk.Box(), use_code=lambda *args: photo.Photo.use_code(app, *args))
for text, label, want in (('smsto:5550100:a b', 'Message', 'sms:5550100?body=a%20b'), ('WIFI:S:My Net;P:x;;', 'Connect', 'WIFI:S:My Net;P:x;;'),
                          ('BEGIN:VEVENT\nSUMMARY:x\nDTSTART:20270105\nEND:VEVENT', 'Add', str(home / 'a52-event.ics')), ('words', None, None)):
    photo.Photo.tell_code(app, text)
    assert app.code_bar.get_visible() and app.visit.get_visible() == bool(label), text
    if label:
        assert app.visit.get_label() == label
        photo.Photo.use_code(app, app.visit)
        wait((home / 'got').exists)
        assert (home / 'got').read_text().removeprefix('file://') == want, ((home / 'got').read_text(), want)
        (home / 'got').unlink()
assert app.code_more.get_visible() and app.code_rest.get_first_child().get_child().get_child().get_text() == 'words'      # the whole text
photo.Photo.tell_code(app, 'BEGIN:VCARD\nFN:John Doe\nTEL:5550100\nEND:VCARD')
keys = {key.get_label(): key for key in app.code_rest}
assert app.code_more.get_visible() and {'Add to contacts', 'Message'} <= set(keys) <= {'Add to contacts', 'Message', 'Call'}, set(keys)
for label, want in ('Message', 'sms:5550100'), ('Add to contacts', str(home / 'a52-contact.vcf')):
    keys[label].emit('clicked')
    wait((home / 'got').exists)
    assert (home / 'got').read_text().removeprefix('file://') == want
    (home / 'got').unlink()
photo.Photo.tell_code(app, 'mailto:a@example.org')
assert app.visit.get_visible() == bool(Gio.AppInfo.get_default_for_uri_scheme('mailto'))
assert (home / 'a52-event.ics').read_text().count('\n') == 8
print('ok')
