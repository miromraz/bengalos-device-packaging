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
    for app.camera, app.options['flash'], app.mode, light in (('main', 2, 'preview', None), ('macro', 1, 'preview', None), ('macro', 2, 'preview', '8'),
                                                              ('macro', 2, 'processing', '8'), ('macro', 2, 'idle', '0'), ('macro', 2, 'preview', '8'), ('main', 2, 'preview', '0')):
        photo.Photo.shine(app)
        assert (photo.LAMP.read_text() if photo.LAMP.exists() else None) == light, (app.camera, app.mode)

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

    # The floating shutter goes away on the fixed one, and only there
    kept, off = {}, Gtk.CheckButton()
    app = SimpleNamespace(shutter=Gtk.Button(valign=Gtk.Align.END, halign=Gtk.Align.CENTER), keep_options=kept.update, option_keys={('floating', False): off})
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
        assert off.get_active() == gone and kept['at'] == app.floating.at == (photo.BESIDE if gone else at), (at, kept)
    window.destroy()

    # The watermark: each part by itself
    app = SimpleNamespace(options=dict(marks=0, words='', date=2, clock=1, corner=0, high=False, serif=False, mirror=False, hdr=True), session=SimpleNamespace(), capture_mode='photo', where=None,
                          hold=SimpleNamespace(turn=0), turned=0, finder=None, beauty=None, scenes=None, palm=None, tips=None, show_options=lambda: None,
                          window=SimpleNamespace(add_css_class=lambda _: None, remove_css_class=lambda _: None))
    app.keep_options, app.pose = app.options.update, lambda: photo.Photo.pose(app)
    app.pose()
    assert app.session.mark is None
    for part, on, lines in (4, True, [False, '%-I:%M %p']), (2, True, [False, '%Y.%m.%d %-I:%M %p']), (1, True, [photo.mark.NAME, '%Y.%m.%d %-I:%M %p']), (4, False, [photo.mark.NAME, '%Y.%m.%d']):
        photo.Photo.choose_mark(app, SimpleNamespace(get_active=lambda: on), part)
        assert [v or False for v in app.session.mark[:2]] == lines, app.session.mark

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
    app.name_filter = lambda: photo.Photo.name_filter(app)
    app.filter.set_selected(2)
    app.filter.connect('notify::selected', lambda *_: (app.options.update(filter=app.filter_names[app.filter.get_selected()]), app.name_filter()))

    def rename(text):
        app.notice = None
        app.title.set_text(text)
        photo.Photo.rename_filter(app)
        return app.notice, app.title.get_text(), [app.filter.get_model().get_string(n) for n in range(app.filter.get_model().get_n_items())], app.options['filter']

    assert rename(' ../Sea  side ') == (None, 'Sea side', ['None', 'Warm', 'Sea side', 'Filter 2'], 'Sea side') and app.options['other']['filter'] == 'Sea side', rename('')
    assert app.filter_names == [None, 'Warm', 'Sea side', 'Filter 2'] and app.filter.get_selected() == 2 and app.title.get_visible()
    assert sorted((path.name, path.read_bytes()) for path in photo.filters.OWN.iterdir()) == [('Filter 2.png', b'two'), ('Sea side.png', b'one')]
    for taken in 'Warm', 'Filter 2', 'None', 'Classic':
        assert rename(taken)[:2] == ('This name is taken', 'Sea side')
    assert rename(' . ')[:2] == ('A filter needs a name', 'Sea side') and rename('Sea side')[:2] == (None, 'Sea side')
    app.filter.set_selected(1)
    assert not app.title.get_visible() and not app.no_filter.get_visible() and rename('Cold')[3] == 'Warm' and len(list(photo.filters.OWN.iterdir())) == 2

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
    row = photo.finder.Modes(asked.append, 'Photo')
    marks = lambda: ''.join('x' if key.get_active() else '.' for key in row.keys) + row.keys[-1].get_label()
    row.keys[0].emit('clicked')
    assert asked == ['Portrait'] and marks() == '.x..More', (asked, marks())
    row.next(1), row.next(-1)
    row.set('Night')
    assert marks() == '...xNight'
    row.next(1), row.next(-1)
    row.keys[2].set_visible(False)
    row.next(-1)
    row.set('Portrait')
    row.next(-1)
    assert asked == ['Portrait', 'Video', 'Portrait', 'Video', 'Photo'] and marks() == 'x...More', asked
    photo.CHOICES, choices = (('', 'main', 'photo'), ('', 'front', 'photo'), ('', 'main', 'portrait'), ('', 'wide', None), ('', 'macro', None), ('', 'main', 'hdr'), ('', 'main', 'pro')), photo.CHOICES
    app = SimpleNamespace(lens=Gtk.DropDown.new_from_strings(['x'] * 7), mode='preview', options=dict(selfie=True, full=[]), mode_bar=row)
    app.usual = lambda side: photo.Photo.usual(app, side)
    named = [app.lens.set_selected(n) or photo.Photo.mode_name(app) for n in range(7)]
    assert named == ['Photo', 'Photo', 'Portrait', 'Photo', 'Macro', 'HDR', 'Pro'], named
    for side, name, place in (True, 'Photo', 1), (False, 'Photo', 0), (True, 'Portrait', 2):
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
app = SimpleNamespace(lens=Gtk.DropDown.new_from_strings([label for label, *_ in photo.CHOICES]), options=dict(flash=1, timer=0, shape='3:4'), by_hand=lambda: (None, None))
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
(home / 'mimeapps.list').write_text('[Default Applications]\n' + ''.join(f'{kind}=taker.desktop\n' for kind in ('x-scheme-handler/sms', 'x-scheme-handler/wifi', 'text/calendar')))
app = SimpleNamespace(code=Gtk.Label(), visit=Gtk.Button(), code_bar=Gtk.Box(), window=Gtk.Window(), used=('', 0))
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
photo.Photo.tell_code(app, 'mailto:a@example.org')
assert app.visit.get_visible() == bool(Gio.AppInfo.get_default_for_uri_scheme('mailto'))
assert (home / 'a52-event.ics').read_text().count('\n') == 8
print('ok')
