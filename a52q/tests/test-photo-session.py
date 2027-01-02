#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Real seqpacket, fd transfer and JPEG. No camera, microphone or display."""
from concurrent.futures import ThreadPoolExecutor
import os
from datetime import datetime
from pathlib import Path
import runpy
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / name) for name in ('photos', 'recording')]
import photo_session as live

fixtures = runpy.run_path(str(root / 'tests/test-photo.py'))


class Buttons(unittest.TestCase):
    def test_press_switch_close(self):
        import a52_photo as ui

        app = Mock(camera='main', capture_mode='photo', closing=False, mode='preview', timer=0, shot=0, pages=None, scenes=None, scanning=None, crammed=lambda: False, options=dict(full=[], timer=2, flash=0, heif=False))
        app.shoot.side_effect = lambda: ui.Photo.shoot(app)
        app.cancel.side_effect = lambda: ui.Photo.cancel(app)
        app.count.side_effect = lambda seconds: ui.Photo.count(app, seconds)
        app.session.fallback = False
        app.shutter.get_sensitive.return_value = True
        app.fresh.return_value = True
        app.barred = lambda: ui.Photo.barred(app)
        app.controls.side_effect = lambda value: app.shutter.get_sensitive.configure_mock(return_value=value)
        app.hidden.side_effect = lambda: ui.Photo.hidden(app)
        app.halt.side_effect = lambda *args: ui.Photo.halt(app, *args)
        with patch.object(ui, 'pictures', return_value=Path('folder')), patch.object(ui.GLib, 'timeout_add', return_value=7), \
                patch.object(ui.GLib, 'source_remove') as removed:
            ui.Photo.tap(app)                       # starts the timer
            self.assertTrue(ui.Photo.tick(app))
            ui.Photo.tap(app)                       # takes it back
            removed.assert_called_once_with(7)
            self.assertEqual((app.timer, app.mode), (0, 'preview'))
            app.session.press.assert_not_called()
            app.options['timer'] = 0
            ui.Photo.wave(app)                      # an open palm: 2 s, and only once
            self.assertEqual((app.left, app.timer), (2, 7))
            app.left = 1
            ui.Photo.wave(app)
            self.assertEqual(app.left, 1)
            ui.Photo.tap(app)
            app.palm.wanted = False
            ui.Photo.wave(app)
            self.assertEqual(app.timer, 0)
            app.options['timer'] = 2
            ui.Photo.tap(app)
            self.assertEqual([ui.Photo.tick(app), ui.Photo.tick(app)], [True, False])
            ui.Photo.tap(app)
        self.assertEqual(app.mode, 'processing')
        app.shutter.set_label.assert_called_with('Saving…')
        app.session.press.assert_called_once()
        app.lens.get_selected.return_value = 1
        ui.Photo.switch(app)
        self.assertEqual(app.capture_mode, 'photo')
        self.assertEqual(app.camera, 'main')
        app.stop.set.assert_not_called()
        self.assertTrue(ui.Photo.close(app))
        app.stop.set.assert_called_once()
        app.newest, app.go_on = 0, lambda: ui.Photo.go_on(app)
        ui.Photo.saved(app, Path('folder/test.jpg'))
        app.review.saved.assert_called_once()
        self.assertEqual(app.mode, 'stop')

    def test_film(self):
        """The shutter held down records until the finger leaves. Pushed up, it records until the next touch."""
        import a52_photo as ui

        app = Mock(camera='main', capture_mode='photo', mode='preview', timer=0, shot=0, pulled=False, spent=False, locked=False, gif=None, recorder=None, crammed=lambda: False, options=dict(filter=None, at=None), floating=Mock(at=None))
        app.session.full = app.session.fallback = False
        app.end_hold, app.upright, app.where.now.return_value = lambda: ui.Photo.end_hold(app), lambda: (6, False), (48.8584, 2.2945, None, 0)
        with patch.object(ui.clip, 'Clip', type('Clip', (), dict(__init__=lambda self, *args: setattr(self, 'args', args), finish=lambda self: None))), \
                patch.object(ui.GLib, 'idle_add'):
            for change in dict(capture_mode='night'), dict(timer=5), dict(mode='processing'):
                with patch.multiple(app, **change):
                    ui.Photo.film(app, Mock())
                    self.assertFalse(app.pulled)
            finger, app.let_go = Mock(), lambda: ui.Photo.let_go(app)
            with patch.object(ui.clip, 'ready') as ready:       # loads while the finger waits
                ui.Photo.touched(app)
                ui.Photo.let_go(app)
                ready.return_value.kill.assert_called_once()
                self.assertIsNone(app.recorder)
                ui.Photo.touched(app)
            ui.Photo.film(app, finger)
            finger.set_state.assert_called_once()
            path, part, *rest = app.gif.args
            self.assertRegex(path.name, r'^A52-\d+-\d+\.mp4$')
            self.assertEqual((part, rest), (app.finder.size, [6, False, ['-metadata', 'location=+48.8584+002.2945/'], ready.return_value, None]))
            self.assertIsNone(app.recorder)
            ui.Photo.pull(app, finger, 0, 40)
            self.assertFalse(app.locked)
            ui.Photo.let_go(app)
            self.assertTrue(app.gif is None and not app.pulled)
            app.mode = 'preview'
            ui.Photo.film(app, finger)
            ui.Photo.pull(app, finger, 0, -40)
            ui.Photo.let_go(app)
            self.assertTrue(app.gif and app.pulled)
            ui.Photo.let_go(app)
            self.assertTrue(app.gif is None and not app.pulled)
            app.mode, app.options['filter'], app.options['strength'] = 'preview', 'Warm', 4
            with patch.object(ui.filters, 'Filter', lambda *args: args):
                ui.Photo.film(app, finger)
            self.assertEqual(app.gif.args[-1], ('Warm', 4))
            ui.Photo.let_go(app)
            app.options['filter'] = None
        # The lamp burns during the clip if the flash is on, and a key switches it once the finger is gone
        with tempfile.TemporaryDirectory() as folder, patch.object(ui, 'LAMP', Path(folder) / 'lamp'), patch.object(ui.GLib, 'idle_add'), \
                patch.object(ui.clip, 'Clip', type('Clip', (), dict(__init__=lambda self, *args: None, finish=lambda self: None))):
            app.shines = False
            app.weak = None
            app.flash, app.shine = lambda: app.options['flash'], lambda: ui.Photo.shine(app)
            app.lamp_key.set_active.side_effect = lambda on: setattr(app, 'lamp', bool(on))
            for side, flash, advice, light in (('main', 2, None, '8'), ('main', 1, 'Night', '8'), ('main', 1, None, None), ('main', 0, 'Night', None), ('front', 2, None, None)):
                app.camera, app.mode, app.session.advice = side, 'preview', advice
                app.options['flash'] = flash
                ui.LAMP.unlink(missing_ok=True)
                ui.Photo.film(app, Mock())
                self.assertEqual(ui.LAMP.read_text() if ui.LAMP.exists() else None, light, (side, flash, advice))
                ui.Photo.let_go(app)
                self.assertEqual(ui.LAMP.read_text() if ui.LAMP.exists() else None, light and '0', (side, flash, advice))
        app.session.hold.assert_not_called()

    def test_pull(self):
        """Down on the shutter starts one burst, letting go ends it. Other modes, a timer and a short pull do not."""
        import a52_photo as ui

        app = Mock(camera='main', capture_mode='photo', mode='preview', timer=0, shot=0, pulled=False, spent=False, locked=False, gif=None, crammed=lambda: False, floating=Mock(at=None), options=dict(at=None, pull='burst', filter=None))
        app.end_hold, app.burst, app.barred = lambda: ui.Photo.end_hold(app), lambda: ui.Photo.burst(app), lambda: False
        app.upright = lambda: ui.Photo.upright(app)
        with patch.object(ui, 'pictures', return_value=Path('folder')):
            ui.Photo.pull(app, Mock(), 90, 9)
            ui.Photo.pull(app, Mock(), 0, 90)       # with 64 MP
            self.assertIn('megapixels', app.notice)
            app.session.full = False
            with patch.object(app, 'crammed', lambda: True):
                ui.Photo.pull(app, Mock(), 0, 90)
            for change in dict(capture_mode='night'), dict(timer=5), dict(mode='processing'), dict(session=Mock(spec=['press'])):
                with patch.multiple(app, **change):
                    ui.Photo.pull(app, Mock(), 0, 90)
            app.barred = lambda: True
            self.assertFalse(ui.Photo.burst(app))
            app.barred = lambda: False
            app.session.hold.assert_not_called()
            finger = Mock()
            ui.Photo.pull(app, finger, 0, 90)
            ui.Photo.pull(app, finger, 0, 95)
        app.session.hold.assert_called_once()
        finger.set_state.assert_called_once()
        self.assertEqual(app.mode, 'processing')
        name = app.session.hold.call_args[0][0]
        self.assertRegex(name(7).name, r'^A52-main-photo-\d+-\d+-\d+-07\.jpg$')
        app.session.release.assert_not_called()
        ui.Photo.let_go(app)
        ui.Photo.let_go(app)
        app.session.release.assert_called_once()
        app.shutter.set_label.assert_called_with('Saving…')
        # a GIF instead, which 64 MP and filters do not have
        app.options['pull'], app.mode = 'gif', 'preview'
        app.session.core, app.session.turn, app.session.mirror, app.finder.size = fixtures['tool'], 90, False, (1440, 1080)
        with tempfile.TemporaryDirectory() as folder, patch.object(ui, 'pictures', return_value=Path(folder)), \
                patch.object(ui.GLib, 'idle_add') as later:
            for full, look in (True, None), (False, 'Warm'):
                app.session.full, app.options['filter'] = full, look
                app.spent = False
                ui.Photo.pull(app, finger, 0, 90)
                self.assertTrue(app.notice.startswith('No GIF') and not app.pulled)
            app.options['filter'], app.spent = None, False
            ui.Photo.pull(app, finger, 0, 90)
            self.assertTrue(app.pulled and app.gif and app.mode == 'processing' and 'hflip,vflip' in app.gif.looks)
            ui.Photo.let_go(app)
            for _ in range(100):
                if later.called:
                    break
                time.sleep(.01)
        self.assertIsNone(app.gif)
        self.assertEqual(later.call_args[0], (app.saved, None, app.shot))         # no picture came
        app.session.hold.assert_called_once()
        app.session.release.assert_called_once()

    def test_volume_keys(self):
        """A volume key takes a photo on release, held down a burst. Where that is not possible it is a photo all the same."""
        import media_review
        from gi.repository import Gdk

        up, down, use = Gdk.KEY_AudioRaiseVolume, Gdk.KEY_AudioLowerVolume, 'shutter'
        for burst in True, False:
            window, app = Mock(), Mock()
            window.get_focus.return_value = None
            app.hold.return_value = burst
            with patch.object(media_review.Gtk, 'EventControllerKey') as keys:
                media_review.volume_keys(window, lambda: use, app.zoom, app.shoot, app.hold, app.let_go)
            on = {call[0][0]: call[0][1] for call in (*keys.return_value.connect.call_args_list, *window.connect.call_args_list)}
            press, release, front = on['key-pressed'], on['key-released'], on['notify::is-active']
            did = lambda: ([name for name, *_ in app.method_calls], app.reset_mock())[0]
            self.assertFalse(press(None, Gdk.KEY_a))
            for key in Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_WebCam:
                self.assertTrue(press(None, key) and press(None, key))
                release(None, key)
                self.assertEqual(did(), ['shoot'])
            self.assertTrue(press(None, Gdk.KEY_plus) and press(None, Gdk.KEY_KP_Subtract))
            self.assertEqual(app.zoom.call_args_list, [((1,),), ((-1,),)])
            self.assertEqual(did(), ['zoom', 'zoom'])
            window.get_focus.return_value = Mock()      # in a menu
            self.assertFalse(press(None, Gdk.KEY_Return) or press(None, Gdk.KEY_minus))
            release(None, Gdk.KEY_Return)
            self.assertEqual(did(), [])
            self.assertTrue(press(None, up))
            release(None, up)
            self.assertEqual(did(), ['shoot'])
            for key in up, up, up:
                press(None, key)
            release(None, up)
            self.assertEqual(did(), ['hold', 'let_go' if burst else 'shoot'])
            press(None, up)
            press(None, down)       # another key is no repeat
            self.assertEqual(did(), [])
            press(None, down)
            window.is_active.return_value = False
            front()                 # the release goes elsewhere
            self.assertEqual(did(), ['hold', 'let_go'] if burst else ['hold'])
            press(None, down)
            self.assertEqual(did(), [])
            window.is_active.return_value = True
            for use, done in ('sound', []), ('zoom', ['zoom', 'zoom']), ('shutter', ['hold', 'let_go' if burst else 'shoot']):
                window.reset_mock()
                front()
                self.assertEqual([press(None, down), press(None, down)], [use != 'sound'] * 2)
                release(None, down)
                self.assertEqual(did(), done)
                surface = window.get_surface.return_value
                self.assertEqual((surface.restore_system_shortcuts.called, surface.inhibit_system_shortcuts.called), (use == 'sound', use != 'sound'))

    def test_zoom_steps(self):
        """The volume keys zoom by .1x, and between .5x and 1x they change the lens."""
        import finder

        bar, said = finder.ZoomBar(Mock(), lambda zoom: said.append(zoom)), []
        bar.set_visible(True)
        for lens, zoom, way, after, swapped in (('main', 1, 1, 1.1, []), ('main', 1.25, 1, 1.3, []), ('main', 1.25, -1, 1.1, []), ('main', 10, 1, 10, []),
                                                ('main', 1.1, -1, 1, []), ('main', 1, -1, 1, [1]), ('wide', 1, 1, 1, [1]), ('wide', 1, -1, 1, []),
                                                ('front', 1, -1, 1, []), ('front', 1, 1, 1.1, [])):
            bar.lens, bar.zoom = lens, zoom
            said.clear()
            bar.step(way)
            self.assertEqual((bar.zoom, said), (after, swapped), (lens, zoom, way))

    def test_zoom_scale(self):
        """One finger pulls a scale along: each key's mark holds it for 10 units, and the lens changes only at .5x and 1x."""
        import finder

        bar, said = finder.ZoomBar(Mock(), lambda zoom: said.append(zoom)), []
        bar.set_visible(True)

        def pull(lens, zoom, *ways, fixed=False):
            bar.lens, bar.zoom, bar.fixed = lens, zoom, fixed
            said.clear()
            bar.grab()
            for way in ways:
                bar.pull(Mock(), way, 0)
                if bar.wanted:
                    bar.reach()
            shown = bar.dial
            bar.let_go()
            return round(bar.zoom, 3), said[:], shown

        self.assertEqual([(bar.place(zoom), bar.at(bar.place(zoom))) for zoom in (.5, 1, 2, 3, 4, 10)],
                         [(0, .5), (56, 1), (112, 2), (140, 3), (168, 4), (238, 10)])
        self.assertEqual(pull('main', 1, -4), (1, [], None))                            # still a touch of the key
        self.assertFalse(bar.leaves)
        self.assertEqual(pull('main', 1, -6, -28), (1.5, [], 84))
        self.assertTrue(bar.leaves and not bar.keys[1].get_can_target())
        self.assertEqual(pull('main', 1, -28, -58, -66), (2, [], 112))                  # held at 2x
        self.assertEqual(pull('main', 1, -28, -58, -66, -94), (3, [], 140))             # and off again
        self.assertEqual(pull('main', 1, -28, -58, -40), (round(1 + 50 / 56, 3), [], 106))
        self.assertEqual(pull('main', 3, -400, -500), (10, [], 238))
        self.assertEqual(pull('main', 1, 30, 55), (1, [], 1))                           # nothing on the way
        self.assertEqual(pull('main', 1, 30, 56, 80), (1, [1], 0))
        self.assertEqual(pull('wide', 1, -30, -55), (1, [], 55))
        self.assertEqual(pull('wide', 1, -30, -56, -90), (1, [1], 56))
        self.assertEqual(pull('wide', 1, -28, fixed=True), (1.5, [], 28))               # a recording stays on its lens
        self.assertEqual(pull('wide', 1, -400, -500, fixed=True), (10, [], bar.place(5)))
        self.assertEqual(pull('main', 1, 60, 90, fixed=True), (1, [], 56))
        self.assertEqual(pull('front', 1, 60, 90), (1, [], 56))
        bar.close()
        self.assertTrue(bar.dial is None and bar.keys[1].get_can_target())
        bar.grab()
        bar.pull(Mock(), -28, 0)
        bar.let_go()
        bar.reach()                                                                     # the camera's turn comes after the finger has left
        self.assertEqual((round(bar.zoom, 3), bar.dial), (1.5, 84))
        bar.steps = 1, 1.5
        bar.set(1)
        self.assertTrue(bar.dial is None and not bar.leaves)
        self.assertEqual(pull('front', 1, -30), (1, [], None))                          # two angles only

        def step(lens, zoom, way, other=True, fixed=False):
            bar.lens, bar.zoom, bar.fixed, bar.steps = lens, zoom, fixed, finder.ZOOMS
            bar.keys[0].set_visible(other)
            said.clear()
            bar.step(way)
            return round(bar.zoom, 3), said[:]

        self.assertEqual([step('main', 1, 1), step('main', 1, -1), step('wide', 1, 1)], [(1.1, []), (1, [1]), (1, [1])])
        self.assertEqual(step('main', 1, -1, other=False), (1, []))                     # Pro and Food have no other lens
        self.assertEqual(step('wide', 6, 1, fixed=True), (6.1, []))                     # a recording goes on from where it is

    def test_next_photo(self):
        """The next photo can start while the last one is merged. The small picture shows the newest, whichever is ready first."""
        import a52_photo as ui

        app = Mock(mode='preview', shot=3, newest=0, closing=False, scanning=None)        # 1 and 2 are in the works
        ui.Photo.saved(app, Path('folder/2.jpg'), 2)
        ui.Photo.saved(app, Path('folder/1.jpg'), 1, 'Saved without HDR')
        app.review.saved.assert_called_once_with(Path('folder/2.jpg'))
        self.assertEqual((app.notice, app.mode), ('Saved without HDR', 'preview'))
        app.go_on.assert_not_called()

        app = Mock(mode='processing', shot=1, options=dict(floating=False, group=False), scanning=None, pulled=False, scenes=None, pages=None, palm=None, voice=None, codes=None, frame=None)
        app.go_on, app.session.details = lambda: ui.Photo.go_on(app), {}
        app.lens.get_selected.return_value, app.camera, app.capture_mode = 0, 'main', 'photo'
        app.session.proceed.return_value = False
        ui.Photo.display(app)
        self.assertEqual((app.mode, app.shot), ('processing', 1))
        app.session.proceed.return_value = True
        ui.Photo.display(app)
        self.assertEqual((app.mode, app.shot), ('preview', 2))
        app.halt.assert_not_called()
        app.mode, app.lens.get_selected.return_value = 'processing', 1      # the launcher asked for a selfie meanwhile
        ui.Photo.go_on(app)
        self.assertEqual(app.halt.call_args.args[0], 'switch')

    def test_interrupted(self):
        """What was ordered is finished when the window goes or the camera fails, and nothing else stays behind."""
        import a52_photo as ui

        app = Mock(mode='processing', shot=2, newest=0, closing=False, scanning=None)
        app.go_on = lambda: ui.Photo.go_on(app)
        app.lens.get_selected.return_value, app.camera, app.capture_mode = 0, 'main', 'photo'
        ui.Photo.saved(app, Path('folder/old.mp4'), 1)      # a clip from before this photo
        app.review.saved.assert_called_once()
        self.assertEqual(app.mode, 'processing')
        app.controls.assert_not_called()
        ui.Photo.saved(app, Path('folder/new.jpg'), 2)
        self.assertEqual(app.mode, 'preview')
        for mode in 'stitch', 'shutter':
            app = Mock(mode=mode, closing=True)
            app.seen.return_value, app.sweep.problem = False, None
            with patch.object(ui.threading, 'Thread') as thread:
                ui.Photo.finished(app, None)
            thread.return_value.start.assert_called_once()
            self.assertEqual(app.mode, 'saving')
            app.window.close.assert_not_called()
        app = Mock(mode='preview', closing=False, sweep=None)
        app.seen.return_value = False
        ui.Photo.finished(app, 'the camera failed')
        app.cancel.assert_called_once()
        app.end_hold.assert_called_once()
        self.assertEqual(app.mode, 'idle')

    def test_other_lens(self):
        import a52_photo as ui

        with patch.object(ui, 'CHOICES', [('', *c) for c in (('main', 'photo'), ('main', 'night'), ('main', 'pro'), ('wide', None), ('wide', 'night'))]):
            for one, other in ((('main', 'photo'), ('wide', None)), (('wide', None), ('main', 'photo')), (('wide', 'night'), ('main', 'night')),
                               (('main', 'night'), ('wide', 'night')), (('main', 'pro'), None)):
                self.assertEqual(ui.Photo.beside(*one), other)

    def test_shapes_can_be_cut(self):
        """H.264 is cut in steps of two."""
        import a52_photo as ui

        for camera in 'main', 'front', 'wide', 'macro':
            for shape in ui.photo_session.SHAPES:
                app = Mock(camera=camera, capture_mode='photo', options=dict(shape=shape, grid=False, tips=False))
                ui.Photo.shape(app)
                w, h = ui.photo_session.picture_size(camera, 'photo', shape)
                self.assertTrue(all(side % 2 == 0 for side in app.finder.size), (camera, shape, app.finder.size))
                self.assertAlmostEqual(app.finder.size[0] / app.finder.size[1], w / h, delta=.01)

    def test_page_in_the_shown_part(self):
        """Its corners are those of the saved photo, which is square here. One that is cut off cannot be scanned."""
        import a52_photo as ui

        app = Mock(view=(1440, 1080), options=dict(pages=True))
        app.finder.size, app.finder.get_intrinsic_aspect_ratio.return_value = (1080, 1080), 1
        app.preview.get_width.return_value = app.preview.get_height.return_value = 360
        ui.Photo.show_page(app, [(.25, .5), (.75, .5), (.75, .875), (.25, .875)])
        self.assertEqual(app.finder.page, [(.25, .5), (.75, .5), (.75, 1), (.25, 1)])
        ui.Photo.show_page(app, [(.25, .1), (.75, .5), (.75, .875), (.25, .875)])
        self.assertIsNone(app.finder.page)

    def test_scan_survives_a_full_disk(self):
        import scan

        with tempfile.TemporaryDirectory() as folder, patch.object(scan.GLib, 'idle_add') as later:
            photo, editor = Path(folder, '.scan.jpg'), Mock()
            photo.write_bytes(b'x')
            with patch.object(scan, 'straighten', side_effect=OSError('full')):
                scan.Editor.write(editor, photo, [])
            later.assert_called_once_with(editor.failed)
            self.assertTrue(photo.exists())
            with patch.object(scan, 'straighten'):
                scan.Editor.write(editor, photo, [])
            self.assertEqual(later.call_args[0], (editor.finish, Path(folder, 'scan.jpg')))
            self.assertFalse(photo.exists())

    def test_voice_without_its_programs(self):
        import voice

        first, listener = Mock(), voice.Voice(None)
        with patch.object(voice.subprocess, 'Popen', side_effect=[first, FileNotFoundError]):
            self.assertRaises(OSError, listener.want, True)
        first.kill.assert_called_once()
        self.assertFalse(listener.parts)

    def test_auxiliary_tap_restarts_only_before_press(self):
        import a52_photo as ui

        for lens in ('front', 'wide', 'macro'):
            app = Mock(camera=lens, capture_mode='photo', closing=False, mode='preview', timer=0, pages=None, scenes=None, scanning=None, crammed=lambda: False, options=dict(timer=0))
            app.shoot.side_effect = lambda: ui.Photo.shoot(app)
            app.session.fallback, app.barred = True, lambda: False
            ui.Photo.tap(app)
            app.halt.assert_called_once_with('shutter', 'Hold still…')
            app.session.press.assert_not_called()

    def test_white_screen(self):
        """Front's flash: never, always, or in the dark"""
        import a52_photo as ui

        for flash, advice, lit, mode, *weak in ((2, 'Flash', 0, 'night', 'cold'), (2, 'Flash', 0, 'photo', 'cold'), (0, 'Flash', 0, 'photo'), (1, 'Flash', 1, 'photo'), (1, 'nothing', 0, 'photo'), (1, None, 0, 'photo'),
                                         (2, 'nothing', 1, 'photo'), (0, 'Flash', 1, 'night'), (2, 'nothing', 0, 'night'),
                                         (2, 'nothing', 1, 'portrait'), (1, 'Flash', 1, 'portrait'), (0, 'Flash', 0, 'portrait')):
            app = Mock(camera='front', capture_mode=mode, closing=False, mode='preview', shot=0, scenes=None, weak=bool(weak), scanning=None, crammed=lambda: False,
                       options=dict(flash=flash, heif=True))
            app.flash.side_effect = lambda: ui.Photo.flash(app)
            app.lights_up.side_effect = lambda lens, mode: ui.Photo.lights_up(app, lens, mode)
            app.session.fallback, app.session.advice = False, advice
            app.white.get_visible.return_value = False
            with patch.object(ui, 'pictures', return_value=Path('folder')), patch.object(ui.GLib, 'timeout_add'):
                ui.Photo.shoot(app)
            app.spare.assert_called_once_with(False)        # the battery can be empty by now
            self.assertEqual((app.light.call_count, app.session.press.call_count), (lit, 1 - lit), (flash, advice))
            if lit:
                app.light.assert_called_with(True, mode == 'night')
            elif mode == 'photo':
                self.assertEqual(app.session.press.call_args[0][0].suffix, '.heic')

    def test_flower(self):
        """0.4 EV less, and the user's own choice a fifth stronger towards bright and weaker towards dark"""
        import a52_photo as ui

        for own, less in (None, -.4), (0, -.4), (1, .8), (-1, -1.2), (2, 2), (-2, -2):
            app = Mock(flower=False, manual=own if own is None else SimpleNamespace(ev=own))
            for flower in False, True, True, False:
                ui.Photo.expose(app, flower)
            self.assertEqual([call.args[0] for call in app.session.command.call_args_list],
                             [f'set exposure-value {less:g}', f'set exposure-value {own or 0:g}'])

    def test_scene_colours(self):
        """The colours follow the scene only with the optimizer, and stay through a photo"""
        import a52_photo as ui

        app = Mock(mode='preview', options=dict(floating=False, group=False), camera='main', capture_mode='photo', scanning=None,
                   pages=None, palm=None, voice=None, codes=None, frame=None, tips=None)
        app.session.fallback = app.session.proceed.return_value = app.flash.return_value = False
        app.room.return_value, app.session.details, app.scenes.colours = 999, {}, {4: (1.05, .95), 18: (1, .9)}
        for seen, chosen, mode, colours in ((4, True, 'preview', (1.05, .95)), (4, True, 'processing', None), (2, True, 'preview', (1, 1)),
                                            (18, True, 'preview', (1, .9)), (18, False, 'preview', (1, 1))):
            app.scenes.scene, app.optimizes.return_value, app.mode = seen, chosen, mode
            app.session.shift.reset_mock()
            ui.Photo.display(app)
            self.assertEqual([call.args[0] for call in app.session.shift.call_args_list], [colours] * bool(colours), (seen, mode))

    def test_hints(self):
        """Macro only from Main, Night from Main and Ultra-wide and only in three viewfinders until it is used"""
        import a52_photo as ui

        app = Mock(camera='main', hint=None, counted=False, options=dict(nights=1), mode='preview')
        app.scan_key.get_visible.return_value = app.editor.get_visible.return_value = False
        app.keep_options.side_effect = app.options.update

        def offer(advice):
            ui.Photo.offer(app, advice)
            return app.hint
        with patch.object(ui, 'CHOICES', (('', 'main', 'photo'), ('', 'main', 'night'), ('', 'wide', 'night'), ('', 'macro', None))):
            self.assertEqual([offer(None), offer('Macro'), offer('nothing')], [None, ('macro', None), None])
            self.assertEqual([offer('Night'), offer(None), offer('Night')], [('main', 'night'), None, ('main', 'night')])
            self.assertEqual(app.options['nights'], 2)
            app.hint_key.set_label.assert_called_with('Use Night mode')
            app.scan_key.get_visible.return_value = True
            self.assertIsNone(offer('Night'))
            app.scan_key.get_visible.return_value = app.counted = False
            app.camera = 'wide'
            self.assertEqual([offer('Macro'), offer('Night')], [None, ('wide', 'night')])
            app.counted = False
            self.assertIsNone(offer('Night'))       # the fourth viewfinder
            app.camera, app.options['nights'] = 'front', 0
            self.assertEqual([offer('Macro'), offer('Night')], [None, None])
            app.camera = 'wide'
            offer('Night')
            ui.Photo.take_hint(app)
            app.lens.set_selected.assert_called_once_with(2)
            self.assertEqual(app.options['nights'], 0)


class Capture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.saved = []
        self.session = live.Session('main', 'photo', None, self.saved.append)
        self.session.core['size'] = lambda camera, mode: (320, 240)
        self.session.folder = self.folder
        self.session.channel, self.camera = socket.socketpair(type=socket.SOCK_SEQPACKET)
        self.addCleanup(self.camera.close)
        self.addCleanup(self.session.channel.close)
        self.output = self.folder / 'test.jpg'
        self.stop = threading.Event()
        self.log = self.enterContext(tempfile.TemporaryFile(dir=tmp.name))
        read, write = os.pipe()
        self.pipe = self.enterContext(os.fdopen(read, 'rb'))
        self.writer = self.enterContext(os.fdopen(write, 'wb'))
        self.enterContext(patch.object(live, 'SIZE', 4))
        self.frames = []
        self.worker = self.enterContext(ThreadPoolExecutor(1))
        self.runner = self.enterContext(ThreadPoolExecutor(1))

    def start(self, burst=None):
        self.task = self.runner.submit(self.session.loop, self.pipe, self.log, self.frames.append,
                                       self.stop, self.worker)
        self.camera.send(b'R')
        for _ in range(100):
            self.writer.write(b'abcd')
            self.writer.flush()
            time.sleep(.005)
            if self.session.ready:
                break
        if burst:
            self.assertTrue(self.session.hold(burst))
            return
        self.assertTrue(self.session.press(self.output))
        return struct.unpack('=Q', self.camera.recv(8))[0]

    def test_advice(self):
        self.task = self.runner.submit(self.session.loop, self.pipe, self.log, self.frames.append,
                                       self.stop, self.worker)
        for text, advice in (('[1] INFO IPACamss camss.cpp:9 Stock suggests Night\n', 'Night'),
                             ('other\nStock sees a group\nStock suggests Macro\nStock suggests nothing\n', 'nothing')):
            self.log.write(text.encode())
            self.log.flush()
            deadline = time.monotonic() + 5
            while self.session.advice != advice and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertEqual((self.session.advice, self.session.group), (advice, advice == 'nothing'))
        self.drain()

    def reply(self, stamp, log, times=1, first=None, gain=2):
        self.log.write(log.encode())
        self.log.flush()
        data = f'{stamp} {first or stamp} {first or stamp}\nExposureTime = 80001\nAnalogueGain = {gain}\n'.encode()
        with tempfile.TemporaryFile(dir=self.folder) as picture:
            picture.write(bytes([128]) * (320 * 240 * 3 // 2 * times))
            picture.flush()
            socket.send_fds(self.camera, [data], [picture.fileno()])

    def drain(self):
        self.stop.set()
        self.task.result(timeout=5)
        self.assertFalse(self.session.busy)
        self.assertFalse(self.session.press(self.output))

    def test_private_converter_channel(self):
        env = dict(LIBCAMERA_A52Q_IPE='multi')
        with patch.object(live, 'LIB', self.folder):
            with live.converter(env, self.log) as fds:
                self.assertEqual(fds, ())
            (self.folder / 'video_snap.py').write_text(
                "import socket, sys\n"
                "with socket.socket(fileno=int(sys.argv[1])) as server:\n"
                "    while data := server.recv(32): server.sendall(data[::-1])\n")
            with live.converter(env, self.log) as fds:
                self.assertEqual(fds, (int(env['LIBCAMERA_CAMSS_SNAPSHOT_IPE_FD']),))
                subprocess.run([sys.executable, '-B', '-c', """
import os, socket
with socket.socket(fileno=int(os.environ['LIBCAMERA_CAMSS_SNAPSHOT_IPE_FD'])) as client:
    for frame in (b'first', b'second'):
        client.sendall(frame)
        assert client.recv(32) == frame[::-1]
"""], env=env, pass_fds=fds, check=True, timeout=5)

    def test_full_size_without_raw(self):
        self.session.full = True
        self.test_preview_keeps_moving_without_raw('main')

    def test_preview_keeps_moving_without_raw(self, camera='front'):
        self.session.camera = camera
        self.task = self.runner.submit(self.session.loop, self.pipe, self.log, self.frames.append,
                                       self.stop, self.worker)
        try:
            for _ in range(90):
                self.writer.write(b'abcd')
                self.writer.flush()
                time.sleep(.02)
                if self.session.fallback:
                    break
            self.assertTrue(self.session.fallback)
            self.camera.send(b'R')
            self.writer.write(b'efgh')
            self.writer.flush()
            time.sleep(.08)
            self.assertIn(b'efgh', self.frames)
            self.assertFalse(self.session.ready)
            self.assertFalse(self.session.press(self.output))
        finally:
            self.drain()

    def test_night_bright_scene(self):
        self.session.mode = 'night'
        self.reply(self.start(), fixtures['THREE'])
        self.drain()
        self.assertEqual(self.saved, [self.output])
        self.assertEqual(self.session.details['frames'], 3)
        stages = [self.session.details[key] for key in ('received', 'validated', 'toned', 'encoded', 'saved')]
        self.assertEqual(stages, sorted(stages))

    def test_failed_merge_keeps_the_photo(self):
        self.session.mode = 'hdr'
        failed = fixtures['HDR'].split('HDR photo: merged in')[0]
        for error in ('library error 23 after 7 raws, taking the picture without HDR', 'library error 23',
                      'too little free memory, taking one without'):
            with self.subTest(error):
                self.saved.clear()
                self.session.note, self.session.details = None, dict(zoom=1)
                shot = SimpleNamespace(stdout='ExposureTime = 80001\n', stderr=f'{failed}ERROR HDR photo: {error}\n')
                raw = tempfile.TemporaryFile(dir=self.folder)
                raw.write(bytes([128]) * (320 * 240 * 3 // 2))
                raw.flush()
                output = self.folder / f'{len(error)}.jpg'
                request = time.monotonic_ns(), datetime.now(), output, None
                if 'taking' in error:
                    self.assertEqual(self.session.publish(raw, shot, request), output)
                    self.assertEqual(self.session.note, 'Saved without HDR')
                else:
                    self.assertRaises(ValueError, self.session.publish, raw, shot, request)
                self.assertEqual(output.exists(), 'taking' in error)

    def test_shapes(self):
        enlarge, sizes = self.session.core['enlarge'], live.SIZES
        for (camera, kind), wanted in sizes.items():
            w, h = sizes[camera, 'photo' if kind == 'wide' else kind][0]
            for to in wanted:
                for zoom in (1, live.NARROW, 10):
                    parts = enlarge(w, h, zoom, to)
                    cut = [int(v.split('=')[1]) for v in parts if v.split('=')[0] in ('left', 'right', 'top', 'bottom')] or [0] * 4
                    self.assertTrue(all(v >= 0 and v % 2 == 0 for v in cut))
                    wide, high = w - cut[0] - cut[1], h - cut[2] - cut[3]
                    self.assertLess(abs(wide / high / (to[0] / to[1]) - 1), .015)
                    self.assertLess(abs(min(w / wide, h / high) / zoom - 1), .015)
                    if zoom == 1 and to != (3472, 3472) and kind != 'wide':
                        self.assertEqual((wide, high), to)
        self.assertEqual(live.picture_size('front', 'night', '3:4', 1), (4000, 3000))
        self.assertEqual(live.picture_size('front', 'hdr', 'Full'), (3264, 1472))

    def test_start_double_and_switch(self):
        self.assertFalse(self.session.press(self.output))
        stamp = self.start()
        self.assertFalse(self.session.press(self.folder / 'other.jpg'))
        # A switch stops the old session. It cannot change the pending shot.
        self.stop.set()
        self.assertFalse(self.session.press(self.output))
        self.reply(stamp, fixtures['THREE'])
        self.drain()
        self.assertEqual(self.saved, [self.output])
        self.assertEqual(self.session.details['frames'], 3)
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)
        with Image.open(self.output) as image:
            self.assertEqual(image.getexif()[274], 6)
            self.assertEqual(image.size, (320, 240))

    def test_close_while_publishing(self):
        stamp = self.start()
        blocked, release = threading.Event(), threading.Event()
        original = self.session.core['publish']

        def pause(*args):
            blocked.set()
            release.wait(3)
            return original(*args)

        self.session.core['publish'] = pause
        self.reply(stamp, fixtures['THREE'])
        self.assertTrue(blocked.wait(2))
        self.writer.write(b'efgh')
        self.writer.flush()
        self.stop.set()
        self.assertFalse(self.session.press(self.output))
        time.sleep(.08)
        self.assertIn(b'efgh', self.frames)
        release.set()
        self.drain()
        self.assertEqual(self.saved, [self.output])

    def test_camera_error(self):
        stamp = self.start()
        self.camera.send(f'{stamp} 0 0\n'.encode())
        with self.assertRaises(ValueError):
            self.task.result(timeout=3)
        self.assertEqual(self.saved, [None])
        self.assertFalse(self.output.exists())

    def test_disk_full(self):
        stamp = self.start()
        with patch.object(os, 'fsync', side_effect=OSError(28, 'full')):
            self.reply(stamp, fixtures['THREE'])
            self.drain()
        self.assertEqual(self.saved, [None])
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_fallback_refused(self):
        self.reply(self.start(), fixtures['THREE'] + 'taking the first frame\n')
        self.drain()
        self.assertEqual(self.saved, [None])
        self.assertFalse(self.output.exists())

    def test_full_size(self):
        """In good light the full sensor size, else a normal photo made larger. The first starts the camera again."""
        self.session.full, self.session.mode = True, 'native'
        self.session.core['size'] = lambda camera, mode: (640, 480) if mode == 'native' else (320, 240)
        start = '[0:00:01.000000001] [7]  INFO ' + fixtures['METER'].strip() + '\n'
        self.reply(self.start(), start + 'Native RAW 640x480 exposure 1 -> 1 lines\n' + start.replace('1]', '2]'), 4)
        for count, output in enumerate((self.folder / 'small.jpg', None), 1):
            for _ in range(200):
                if len(self.saved) == count:
                    break
                time.sleep(.01)
            if output:
                self.assertIsNone(self.session.note)
                self.assertTrue(self.session.press(output))
                stamp, = struct.unpack('=Q', self.camera.recv(8))
                self.reply(stamp, fixtures['THREE'][len(fixtures['METER']):])
        self.drain()
        self.assertEqual(self.saved, [self.output, self.folder / 'small.jpg'])
        self.assertEqual(self.session.history.count('Stock 3A daemon, pipeline delay '), 1)
        self.assertIn('enlarged', self.session.note)
        for path in self.saved:
            with Image.open(path) as image:
                self.assertEqual(image.size, (640, 480))

    def test_turned(self):
        """Exif's word for each way to hold the phone, as Samsung's app writes it, and Front in a mirror"""
        shot = SimpleNamespace(stdout='ExposureTime = 40000\nAnalogueGain = 2.0\nFlash = 1\n', stderr=fixtures['METER'])
        for camera, mirror, words in ('main', True, (6, 3, 8, 1)), ('front', False, (8, 3, 6, 1)), ('front', True, (8, 1, 6, 3)):
            for turn, word in enumerate(words):
                output = self.folder / f'{camera}-{mirror}-{turn}.jpg'
                self.session.camera, self.session.details = camera, dict(zoom=1, turn=90 * turn, mirror=mirror)
                raw = tempfile.TemporaryFile(dir=self.folder)
                raw.write(bytes([200]) * (320 * 60) + bytes([50]) * (320 * 180) + bytes([128]) * (320 * 120))
                raw.flush()
                self.session.publish(raw, shot, (time.monotonic_ns(), datetime.now(), output, None))
                with Image.open(output) as image:
                    self.assertEqual(image.getexif()[274], word)
                    # The light rows are the first ones, in a mirror the last ones.
                    self.assertEqual(image.convert('L').getpixel((160, 20)) > 150, not (mirror and camera == 'front'))

    def test_lock(self):
        """Exposure and white balance stay until the next touch. After a zoom only the exposure does."""
        told = []
        self.session.command = told.append
        self.session.focus((.5, .25))
        self.assertEqual(told, ['focus 0.5000 0.2500'])
        self.session.fix(True, True)
        locked = ['set exposure-time-mode manual', 'set analogue-gain-mode manual', 'set awb-enable false']
        self.assertEqual((told[1:], self.session.fixed), (locked, True))
        self.session.focus(None, keep=True)
        self.assertEqual((told[4:], self.session.fixed), ([*locked[:2], 'set awb-enable true', 'focus'], True))
        self.session.focus(None)
        self.assertEqual((told[8:], self.session.fixed), (
            ['set exposure-time-mode auto', 'set analogue-gain-mode auto', 'set awb-enable true', 'focus'], False))

    @patch.object(live.pro, 'profile', lambda: (16, 187, 560))
    @patch.object(live.pro, 'presets', lambda: [(5500, 1.9, 1.6)])
    def test_apart(self):
        """In Pro the exposure may have a place of its own. What is set by hand is not locked, and not set free again."""
        told = []
        self.session.command = told.append
        self.session.settings = live.pro.Shot('1/50', None, kelvin=5500, ev=0)
        self.session.focus((.5, .25), light=(.25, .75))
        self.session.fix(True, True)
        self.session.focus((.5, .5), True, True, (.25, .75))
        self.session.focus(None)
        self.assertEqual(told, ['focus 0.5000 0.2500 0.2500 0.7500'] + ['set analogue-gain-mode manual'] * 2
                         + ['focus 0.5000 0.5000 0.2500 0.7500', 'set analogue-gain-mode auto', 'focus'])
        del told[:]
        self.assertTrue(self.session.adjust(live.pro.Shot('1/50', None, kelvin=5500, ev=1)))
        self.assertFalse(self.session.adjust(live.pro.Shot('1/50', 400, kelvin=5500)))
        self.assertEqual(told, ['set exposure-value 1'])

    def test_metering(self):
        """The camera takes it while it runs, and the photo knows it."""
        told = self.session.command = Mock()
        shot = SimpleNamespace(stdout='ExposureTime = 40000\nAnalogueGain = 2.0\nFlash = 1\n', stderr=fixtures['METER'])
        for way, word in (None, 2), ('spot', 3), ('spot', 3), ('matrix', 5), ('centre', 2):
            output = self.folder / f'{told.call_count}-{way}.jpg'
            self.session.metering = way
            self.session.details = dict(zoom=1, metering=self.session.metering)
            raw = tempfile.TemporaryFile(dir=self.folder)
            raw.write(bytes([128]) * (320 * 240 * 3 // 2))
            raw.flush()
            self.session.publish(raw, shot, (time.monotonic_ns(), datetime.now(), output, None))
            with Image.open(output) as image:
                self.assertEqual(image.getexif().get_ifd(34665)[37383], word)
        self.assertEqual([call.args[0].split()[-1] for call in told.call_args_list], ['spot', 'matrix', 'centre-weighted'])

    def test_flash(self):
        """Another message for the driver, and one picture without a merge comes back."""
        self.session.ready, self.session.channel = True, Mock()
        for flash, hdr, camera, wish in ((1, False, 'main', 1), (2, False, 'front', 0), (0, False, 'main', 0),
                                         (0, True, 'main', 4), (1, True, 'main', 5), (2, True, 'front', 4)):
            self.session.flash, self.session.hdr, self.session.camera, self.session.busy = flash, hdr, camera, False
            self.assertTrue(self.session.press(self.output))
            _, *rest = struct.unpack('=2Q' if wish else '=Q', self.session.channel.sendall.call_args[0][0])
            self.assertEqual(rest, [wish] if wish else [])
        self.session.mode = 'night'
        self.session.flash = self.session.busy = 0
        self.assertTrue(self.session.press(self.output))
        self.assertEqual(len(self.session.channel.sendall.call_args[0][0]), 8)
        self.session.mode = 'photo'
        raw = tempfile.TemporaryFile(dir=self.folder)
        raw.write(bytes([128]) * (320 * 240 * 3 // 2))
        raw.flush()
        shot = SimpleNamespace(stdout='ExposureTime = 40000\nAnalogueGain = 2.0\nFlash = 1\n', stderr=fixtures['METER'])
        self.session.publish(raw, shot, self.session.request)
        self.assertIsNone(self.session.note)
        with Image.open(self.output) as image:
            self.assertEqual(image.getexif().get_ifd(0x8769)[37385], 1)

    def asked(self, count):
        self.camera.settimeout(2)
        stamps = [struct.unpack('=2Q', self.camera.recv(17)) for _ in range(count)]
        self.assertEqual({flag for _, flag in stamps}, {3})
        self.camera.settimeout(.1)
        with self.assertRaises(TimeoutError):
            self.camera.recv(17)
        self.camera.settimeout(2)
        return [stamp for stamp, _ in stamps]

    def wait(self):
        for _ in range(300):
            if self.saved:
                return
            time.sleep(.01)

    def test_burst(self):
        self.start(lambda n: self.folder / f'{n:02}.jpg')
        self.assertFalse(self.session.press(self.output))
        stamps = self.asked(6)
        for stamp in stamps[1], stamps[0], stamps[2]:
            self.reply(stamp, '')
        late = stamps[3:] + self.asked(3)
        self.assertEqual(self.session.count, 3)
        self.session.release()
        time.sleep(.05)
        self.assertEqual(self.saved, [])
        for stamp in late:      # exposed after the finger has gone
            self.reply(stamp, '', first=time.monotonic_ns())
        self.wait()
        self.assertEqual(self.saved, [self.folder / '03.jpg'])
        self.assertEqual(self.session.note, '3 photos saved')
        self.assertEqual(sorted(f.name for f in self.folder.glob('*.jpg')), ['01.jpg', '02.jpg', '03.jpg'])
        with Image.open(self.saved[0]) as image:
            self.assertEqual(image.getexif().get_ifd(0x8769)[34855], round(2 * 100 / 3.797))
        self.assertTrue(self.session.press(self.output))
        self.reply(struct.unpack('=Q', self.camera.recv(17))[0], fixtures['THREE'])
        self.drain()
        self.assertEqual(self.saved[1:], [self.output])

    def test_burst_ends(self):
        """At 30 pictures, and after one in the dark. The camera then closes with a photo that failed."""
        self.start(lambda n: self.folder / f'{n:02}.jpg')
        self.camera.settimeout(2)
        for n in range(30):
            self.reply(struct.unpack('=2Q', self.camera.recv(17))[0], '')
        self.wait()
        self.assertEqual(self.saved, [self.folder / '30.jpg'])
        self.saved.clear()
        self.assertTrue(self.session.hold(lambda n: self.folder / f'dark{n}.jpg'))
        for n, stamp in enumerate(self.asked(6)):
            self.reply(stamp, '', first=time.monotonic_ns(), gain=500)
        self.wait()
        self.assertEqual(self.saved, [self.folder / 'dark1.jpg'])
        self.assertIn('dark', self.session.note)
        self.assertTrue(self.session.hold(lambda n: self.folder / f'lost{n}.jpg'))
        stamp = self.asked(6)[0]
        self.camera.send(f'{stamp} {stamp} {stamp}\n'.encode())
        with self.assertRaises(ValueError):
            self.task.result(timeout=5)
        self.session.burst_over()
        self.assertEqual(self.saved[1:], [None])

    def test_repeat(self):
        self.reply(self.start(), fixtures['THREE'])
        for _ in range(200):
            if self.saved:
                break
            time.sleep(.01)
        other = self.folder / 'next.jpg'
        self.assertTrue(self.session.press(other))
        stamp, = struct.unpack('=Q', self.camera.recv(8))
        self.reply(stamp, fixtures['THREE'][len(fixtures['METER']):])
        self.drain()
        self.assertEqual(self.saved, [self.output, other])


if __name__ == '__main__':
    unittest.main()
