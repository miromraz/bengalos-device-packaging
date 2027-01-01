#!/usr/bin/env python3
"""Portrait video recorder for the Galaxy A52 4G."""
from datetime import datetime
import errno
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import shutil
import threading
import time

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
from gi.repository import Gdk, GLib, Gtk

import beauty
import camera_view
import filters
import finder
from frame_picker import FramePicker, pictures
from media_review import Review, volume_keys
import gst_run
import gyro_record
import hfr
import level
import super_slow
import place
import pro
import recorder
import scene
import single_take
import white_balance


try:
    PRO = pro.profile()
except ValueError:
    PRO = None
# The stock camera's steps. Its shutter is never open for longer than a picture of the video.
SPEEDS = pro.SPEEDS[pro.SPEEDS.index('1/30'):]
LAMP = Path('/sys/class/leds/white:torch/brightness')
LENGTHS = [0, 10, 30, 60, 120, 180, 300]  # minutes of a Hyperlapse, 0 without an end
KEPT = Path(GLib.get_user_config_dir()) / 'a52-video.json'      # whether Super Steady was in use, if that is to be kept


def photo_option(name, usual=False):
    """One choice for photos and videos, as in Samsung's camera: the one in the menu of A52 Photo"""
    try:
        value = json.loads((Path(GLib.get_user_config_dir()) / 'a52-photo.json').read_text())[name]
        return value if isinstance(value, str) else value is True
    except (OSError, ValueError, KeyError, TypeError):
        return usual


class Video(Gtk.Application):
    def __init__(self):
        super().__init__(application_id='org.a52q.Video')
        self.window = None
        self.tuning, points = white_balance.prepare()
        self.presets = [None, *white_balance.steps(points)]
        self.mode = 'idle'
        self.stop = None
        self.frame = None
        self.closing = False
        self.inhibitor = 0
        self.shots = None
        self.photo_note = ''
        self.finder = self.direct = None
        self.level = level.Level()
        self.hold = level.Hold(lambda: None)
        self.place = place.Place(lambda text: self.status.set_text(text))
        recorder.video_snap.position = self.place.now
        self.film = beauty.Film()
        self.palm = scene.Palm(lambda: GLib.idle_add(self.wave)) if (scene.ROOT / 'h/hand').is_file() else None
        self.timer = 0
        self.smooth = {}        # by lens on the back or Front, as on the stock camera
        self.next_zoom = 1
        self.lit = False

    def do_activate(self):
        if self.window:
            self.window.present()
            return
        Gtk.Settings.get_default().set_property('gtk-interface-color-scheme', Gtk.InterfaceColorScheme.DARK)      # as on stock: a white one colours selfies
        self.window = Gtk.ApplicationWindow(application=self, title='A52 Video')
        self.window.set_default_size(360, 680)
        self.window.connect('close-request', self.close)
        self.window.connect('notify::is-active', self.focus)
        self.window.connect('unmap', self.hidden)
        self.window.connect('realize', self.watch_surface)
        bar = Gtk.HeaderBar()
        self.camera = Gtk.DropDown.new_from_strings([c[0] for c in recorder.CAMERAS.values()])
        self.camera.set_tooltip_text('Camera')
        self.camera.connect('notify::selected', self.change_camera)
        self.rates = [fps for fps in hfr.RATES['main'] if hfr.available(fps, recorder.MAIN)]
        sizes = self.modes()
        self.resolution = Gtk.DropDown.new_from_strings(sizes)
        self.resolution.connect('notify::selected', self.change_resolution)
        self.resolution.set_tooltip_text('Video mode and resolution')
        choices = Gtk.Box(spacing=6)
        choices.append(self.camera)
        choices.append(self.resolution)
        bar.set_title_widget(choices)
        self.window.set_titlebar(bar)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        body.set_margin_bottom(16)
        body.set_margin_start(12)
        body.set_margin_end(12)
        self.balance = Gtk.DropDown.new_from_strings(
            ['Auto'] + [f'{ct} K' for ct, _, _ in self.presets[1:]])
        self.balance.set_tooltip_text('White balance for preview and video')
        self.balance.connect('notify::selected', self.reconfigure)
        self.balance_row = row = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
        self.balance_label = Gtk.Label(label='White balance')
        row.append(self.balance_label)
        row.append(self.balance)
        self.filters = [None, *filters.names()]
        self.filter = Gtk.DropDown.new_from_strings(['No filter', *self.filters[1:]])
        self.filter.connect('notify::selected', self.adjust)
        self.filter.set_visible(len(self.filter.get_model()) > 1)
        row.append(self.filter)
        body.append(row)
        self.take = Gtk.CheckButton(label='Single Take · 10 seconds', halign=Gtk.Align.CENTER)
        self.take.set_size_request(-1, 44)
        self.take.set_tooltip_text('Record 1080p with sound, choose photos and make a silent replay')
        self.take.connect('toggled', self.change_take)
        body.append(self.take)
        self.hevc = Gtk.CheckButton(label='HEVC', halign=Gtk.Align.CENTER)
        self.hevc.set_tooltip_text('Smaller files. Leave off for H.264 compatibility.')
        self.pro = Gtk.CheckButton(label='Pro', visible=False)
        self.pro.set_tooltip_text('Set shutter, ISO, focus and white balance, also while recording')
        self.pro.connect('toggled', self.adjust)
        formats = Gtk.Box(spacing=16, halign=Gtk.Align.CENTER)
        formats.append(self.hevc)
        formats.append(self.pro)
        self.skin = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, beauty.STRONGEST, 1)
        self.skin.update_property([Gtk.AccessibleProperty.LABEL], ['Smoother skin'])
        self.skin.set_round_digits(0)
        self.skin.set_draw_value(True)
        self.skin.set_value_pos(Gtk.PositionType.RIGHT)
        self.skin.set_size_request(220, 42)
        self.skin.connect('value-changed', self.choose_skin)
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        inner.append(Gtk.Label(label='Smoother skin'))
        inner.append(self.skin)
        self.face = Gtk.MenuButton(icon_name='avatar-default-symbolic', popover=Gtk.Popover(child=inner),
                                   visible=(beauty.ROOT / 'system/vendor').is_dir())
        self.face.update_property([Gtk.AccessibleProperty.LABEL], ['Smoother skin'])
        formats.append(self.face)
        self.lamp = Gtk.ToggleButton(icon_name='display-brightness-symbolic', tooltip_text='Lamp while recording',
                                     visible=os.access(LAMP, os.W_OK))
        self.lamp.update_property([Gtk.AccessibleProperty.LABEL], ['Lamp while recording'])
        self.lamp.connect('toggled', self.shine)
        formats.append(self.lamp)
        self.length = Gtk.DropDown.new_from_strings(['∞'] + [f'{m} min' for m in LENGTHS[1:]])
        self.length.set_tooltip_text('Length of the recording, which then ends by itself')
        self.length.update_property([Gtk.AccessibleProperty.LABEL], ['Length of the recording'])
        formats.append(self.length)
        self.keep = Gtk.CheckButton(label='Keep', tooltip_text='Start with Super Steady the next time too', active=KEPT.is_file())
        self.keep.connect('toggled', self.remember)
        formats.append(self.keep)
        self.reset = Gtk.Button(label='Reset')
        self.reset.connect('clicked', self.reset_pro)
        formats.append(self.reset)
        body.append(formats)
        self.picture = Gtk.Picture(vexpand=True, can_shrink=True)
        self.picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        touch = Gtk.GestureClick()
        touch.connect('pressed', lambda _, _presses, *at: setattr(self, 'put', at))
        touch.connect('released', self.aim)
        self.picture.add_controller(touch)
        self.zoom_bar = finder.ZoomBar(self.set_zoom, self.swap_lens)
        volume_keys(self.window, lambda: photo_option('volume', 'shutter'), self.zoom_bar.step, self.press)
        self.zoom_bar.pinch(self.picture, touch)
        self.panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, visible=False)
        self.speed = Gtk.DropDown.new_from_strings(['Auto'] + [f'{s} s' for s in SPEEDS])
        self.iso = Gtk.DropDown.new_from_strings(['Auto'] + [str(i) for i in pro.ISO])
        self.bias = Gtk.DropDown.new_from_strings([f'{v:+g} EV' if v else '0 EV' for v in pro.EV])
        self.bias.set_selected(pro.EV.index(0))
        row = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        for widget in (Gtk.Label(label='Shutter'), self.speed, Gtk.Label(label='ISO'), self.iso, self.bias):
            row.append(widget)
        for picker in (self.speed, self.iso, self.bias):
            picker.connect('notify::selected', self.adjust)
        self.panel.append(row)
        self.auto_focus = Gtk.ToggleButton(label='Auto focus', active=True)
        self.auto_focus.connect('toggled', self.adjust)
        self.distance = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 10, .1)
        self.distance.update_property([Gtk.AccessibleProperty.LABEL], ['Focus, from far to near'])
        self.distance.add_mark(0, Gtk.PositionType.BOTTOM, '∞')
        self.distance.add_mark(5, Gtk.PositionType.BOTTOM, '20 cm')
        self.distance.add_mark(10, Gtk.PositionType.BOTTOM, '10 cm')
        self.distance.set_size_request(190, 42)
        self.distance.connect('value-changed', self.pull_focus)
        self.peaking = False        # sharp edges are green
        finder.held(self.distance, self.peak)
        focus = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        focus.append(self.auto_focus)
        focus.append(self.distance)
        self.panel.append(focus)
        self.status = Gtk.Label(label='Rear camera · Microphone off', wrap=True,
                                justify=Gtk.Justification.CENTER)
        self.button = Gtk.Button(label='Open camera', halign=Gtk.Align.CENTER)
        self.button.set_size_request(180, 56)
        self.button.add_css_class('pill')
        self.button.connect('clicked', self.tap)
        self.shutter = Gtk.Button.new_from_icon_name('camera-photo-symbolic')
        self.shutter.set_tooltip_text('Save a photo while recording')
        self.shutter.update_property([Gtk.AccessibleProperty.LABEL], ['Take photo'])
        self.shutter.set_size_request(56, 56)
        self.shutter.add_css_class('circular')
        self.shutter.connect('clicked', self.take_photo)
        self.shutter.set_visible(False)
        controls = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        controls.append(self.button)
        controls.append(self.shutter)
        self.strength = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, filters.STRONGEST, 1)
        self.strength.update_property([Gtk.AccessibleProperty.LABEL], ['Filter strength'])
        self.strength.set_value(filters.STRONGEST)
        self.strength.set_draw_value(True)
        self.strength.set_value_pos(Gtk.PositionType.RIGHT)
        self.strength.set_size_request(240, 42)
        self.strength.set_halign(Gtk.Align.CENTER)
        self.strength.connect('value-changed', self.adjust)
        for widget in (self.picture, self.zoom_bar, self.strength, self.panel, self.status, controls):
            body.append(widget)
        self.library = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER)
        self.review = Review('Play last clip', 'Livi', 'org.sigxcpu.Livi.desktop')
        self.review.connect('clicked', self.play_clip)
        playback = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        self.best = Review('View best shot', 'Loupe', 'org.gnome.Loupe.desktop')
        self.best.connect('clicked', self.view_best)
        playback.append(self.review)
        playback.append(self.best)
        self.library.append(playback)
        self.replay = Review('Play silent replay', 'Livi', 'org.sigxcpu.Livi.desktop')
        self.replay.connect('clicked', self.play_replay)
        self.library.append(self.replay)
        frames = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        self.library.append(frames)
        self.browse = Gtk.Button(label='Open video')
        self.browse.set_tooltip_text('Save a photo from a video')
        self.browse.connect('clicked', self.choose_clip)
        self.last = Gtk.Button(label='Frames from last clip')
        self.last.set_visible(False)
        self.review.bind_property('visible', self.last, 'visible')
        self.last.connect('clicked', self.last_frames)
        for button in (self.browse, self.last):
            button.set_size_request(-1, 44)
            frames.append(button)
        body.append(self.library)
        self.recovery = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, halign=Gtk.Align.CENTER)
        self.clips = Gtk.DropDown()
        self.clips.set_tooltip_text('Unfinished recordings')
        self.retry = Gtk.Button(label='Recover clip')
        self.retry.set_size_request(-1, 44)
        self.retry.connect('clicked', self.recover)
        self.recovery.append(self.clips)
        actions = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        self.discard = Gtk.Button(label='Discard…')
        self.discard.connect('clicked', self.confirm_discard)
        actions.append(self.retry)
        actions.append(self.discard)
        self.recovery.append(actions)
        body.append(self.recovery)
        self.refresh_clips()
        try:
            steady = json.loads(KEPT.read_text()) is True
        except (OSError, ValueError):
            steady = False
        self.choices(True)
        if steady and gyro_record.available('wide'):
            self.camera.set_selected(tuple(recorder.CAMERAS).index('wide'))
            self.resolution.set_selected(self.gyro_index)
        self.window.set_child(body)
        self.window.present()
        GLib.timeout_add(60, self.display)

    def refresh_clips(self):
        self.unfinished = recorder.pending(self.video_folder())
        labels = [datetime.fromtimestamp(stamp).strftime('%d %b %H:%M:%S') + ' · ' + lens
                  for stamp, _, lens in self.unfinished]
        self.clips.set_model(Gtk.StringList.new(labels))
        self.recovery.set_visible(bool(labels))

    def confirm_discard(self, *_):
        if self.mode != 'idle' or not self.unfinished:
            return
        _, path, _ = self.unfinished[self.clips.get_selected()]
        try:
            expected = path.lstat()
        except OSError:
            self.refresh_clips()
            return
        title = self.clips.get_selected_item().get_string()
        dialog = Gtk.AlertDialog(message='Delete this unfinished recording?',
                                 detail=f'{title}\nThe original recording and any audio will be lost.',
                                 buttons=['Cancel', 'Delete'], cancel_button=0, default_button=0)
        dialog.choose(self.window, None, self.discard_response, (path, expected))

    def discard_response(self, dialog, result, selection):
        try:
            if dialog.choose_finish(result) == 1:
                recorder.discard(*selection)
                self.status.set_text('Unfinished recording deleted')
        except GLib.Error:
            return
        except (OSError, ValueError):
            self.status.set_text('Could not delete the recording. It may have changed or be in use.')
        self.refresh_clips()

    def recover(self, *_):
        if self.mode != 'idle' or not self.unfinished:
            return
        _, capture, _ = self.unfinished[self.clips.get_selected()]
        self.mode = 'recovering'
        self.library.set_visible(False)
        self.recovery.set_visible(False)
        self.choices(False)
        self.button.set_sensitive(False)
        self.status.set_text('Recovering video…')
        threading.Thread(target=self.retry_worker, args=(capture,)).start()

    def retry_worker(self, capture):
        # A fresh name also handles a collision on the original save.
        output = capture.with_name('A52-recovered-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f.mp4'))
        try:
            recorder.recover(capture, output)
        except Exception as exc:
            tip = 'The clip may be incomplete.'
            if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
                tip = 'Free some space and try again.'
            elif isinstance(exc, BlockingIOError):
                tip = 'The clip is in use.'
            GLib.idle_add(self.finished, None, 'Recovery failed. ' + tip)
        else:
            GLib.idle_add(self.finished, output, None)

    @property
    def last_clip(self):
        return self.review.path

    def last_frames(self, *_):
        if self.mode == 'idle' and not self.closing and self.review.available(self.status):
            self.open_clip(self.last_clip)

    def view_best(self, *_):
        if self.mode == 'idle' and not self.closing:
            self.best.open_saved(self.window, self.status)

    def play_replay(self, *_):
        if self.mode == 'idle' and not self.closing:
            self.replay.open_saved(self.window, self.status)

    def play_clip(self, *_):
        if self.mode == 'idle' and not self.closing:
            self.review.open_saved(self.window, self.status)

    def choose_clip(self, *_):
        dialog = Gtk.FileDialog(title='Choose a video for frame capture')
        mp4 = Gtk.FileFilter()
        mp4.set_name('MP4 videos')
        mp4.add_mime_type('video/mp4')
        dialog.set_default_filter(mp4)
        dialog.open(self.window, None, self.chosen)

    def chosen(self, dialog, result):
        try:
            path = dialog.open_finish(result).get_path()
        except GLib.Error as exc:
            if not exc.matches(Gtk.DialogError.quark(), Gtk.DialogError.DISMISSED):
                self.status.set_text('Could not open video')
            return
        if path:
            self.open_clip(Path(path))
        else:
            self.status.set_text('Choose a video stored on this phone')

    def open_clip(self, path):
        if self.mode == 'idle' and path:
            self.picker = FramePicker(self.window, path)
            self.picker.present()

    @property
    def lens(self):
        return tuple(recorder.CAMERAS)[self.camera.get_selected()]

    def modes(self):
        labels = {1080: '1080p', 2160: '4K', 720: '720p', 1440: 'Square', 'full': 'Full'}
        sizes = ['1080p']
        self.normal_modes = {0: 1080}
        if 2160 in recorder.sizes(self.lens):
            self.normal_modes[1] = 2160
            sizes.append('4K')
        self.lapse_modes = {}
        self.gyro_index = None
        if gyro_record.available(self.lens):
            self.gyro_index = len(sizes)
            sizes.append('Gyro' if self.lens == 'main' else 'Steady')
            if self.lens == 'main' and gyro_record.hyperlapse_available():
                for name, mode, supported in [('4×', 'x4', True),
                                              *((f'{n}×', f'x{n}', gyro_record.speeds_available()) for n in (8, 16, 32, 64)),
                                              ('Auto TL', 'auto', gyro_record.auto_available()),
                                              ('Night TL', 'night', gyro_record.night_available())]:
                    if supported:
                        self.lapse_modes[len(sizes)] = mode
                        sizes.append(name)
        if self.lens in ('front', 'wide'):
            for n in (4, 8, 16, 32, 64):
                self.lapse_modes[len(sizes)] = f'x{n}'
                sizes.append(f'{n}×')
        self.fast_modes = {}
        rates = self.rates if self.lens == 'main' else [
            fps for fps in hfr.RATES.get(self.lens, ())
            if hfr.available(fps, '/base/soc@0/' + recorder.CAMERAS[self.lens][1])]
        for fps in rates:
            self.fast_modes[len(sizes)] = fps
            sizes.append(hfr.LABELS[fps])
        self.slowest = None
        if super_slow.FPS in rates:
            self.slowest = len(sizes)
            self.fast_modes[len(sizes)] = super_slow.FPS
            sizes.append('Super slow')
        for key in recorder.sizes(self.lens):
            if key not in self.normal_modes.values():
                self.normal_modes[len(sizes)] = key
                sizes.append(labels[key])
        return sizes

    def choices(self, enabled):
        main = self.lens == 'main'
        self.camera.set_sensitive(enabled and not self.fps)
        self.take.set_sensitive(enabled and not self.fps)
        self.resolution.set_sensitive(enabled and self.lens != 'macro' and not self.take.get_active())
        self.hevc.set_sensitive(enabled and self.lens != 'macro' and not self.take.get_active()
                                and not self.gyro and not self.super_slow and not self.hyperlapse)
        for widget in (self.balance_label, self.balance):
            widget.set_visible(main and len(self.presets) > 1)
        self.filter.set_sensitive(self.filterable)
        self.face.set_sensitive(self.filterable)
        level = self.smooth.get(self.lens == 'front', 0)
        self.film.level = level if self.filterable else 0
        self.skin.set_value(level)
        self.strength.set_visible(self.look() is not None)
        self.pro.set_visible(bool(PRO) and main)
        self.pro.set_sensitive(enabled and not (self.take.get_active() or self.gyro or self.fps))
        self.balance.set_sensitive((enabled or self.manual) and main and not self.gyro and not self.fps)
        self.show_pro()
        self.lamp.set_sensitive(self.lens in ('main', 'macro') and self.hyperlapse != 'night')
        self.length.set_visible(bool(self.hyperlapse))
        self.length.set_sensitive(enabled)
        self.keep.set_visible(self.super_steady)
        self.shine()

    def shine(self, source=None):
        """
        The lamp is on while recording, as on the stock camera, and as bright as before a flash photo. Super slow is over too soon
        for that and has it in the viewfinder.
        """
        # ponytail: if the app is killed, the lamp stays on until the Torch tile switches it off
        on = (source is not False and (self.mode == 'recording' or self.super_slow and self.mode == 'preview')
              and self.lamp.get_active() and self.lamp.get_sensitive())
        if on != self.lit:
            self.lit = on
            try:
                LAMP.write_text('8' if on else '0')
            except OSError as error:
                print(f'The lamp does not obey: {error}', flush=True)

    @property
    def manual(self):
        return (self.pro.get_active() and self.lens == 'main'
                and not (self.take.get_active() or self.gyro or self.fps))

    def show_pro(self):
        for widget in (self.panel, self.reset):
            widget.set_visible(self.manual)
        self.take.set_visible(not self.manual)
        self.bias.set_visible(not (self.speed.get_selected() and self.iso.get_selected()))

    def reset_pro(self, *_):
        self.speed.set_selected(0)
        self.iso.set_selected(0)
        self.bias.set_selected(pro.EV.index(0))
        self.auto_focus.set_active(True)
        self.balance.set_selected(0)

    def pull_focus(self, *_):
        if self.auto_focus.get_active():
            self.auto_focus.set_active(False)
        else:
            self.adjust()

    def peak(self, on):
        """While a finger holds the focus slider, sharp edges are green in the preview, as in the stock camera."""
        self.peaking = on
        self.film.look = self.look()

    def settings(self):
        """The camera's settings for Pro. All of them, they also undo the ones before."""
        if not PRO or self.lens != 'main':
            return {}
        manual, point = self.manual, self.presets[self.balance.get_selected()]
        speed, iso = (picker.get_selected() if manual else 0 for picker in (self.speed, self.iso))
        # Not ae-enable: it would let both go for a moment.
        chosen = {'exposure-time-mode': 'manual' if speed else 'auto', 'analogue-gain-mode': 'manual' if iso else 'auto'}
        if speed:
            chosen['exposure-time'] = round(1_000_000 * Fraction(SPEEDS[speed - 1]))
        if iso:
            chosen['analogue-gain'] = f'{PRO[0] * pro.ISO[iso - 1] / 100:.4f}'
        if not (speed and iso):
            chosen['exposure-value'] = pro.EV[self.bias.get_selected()] if manual else 0
        if manual and not self.auto_focus.get_active():
            chosen.update({'af-mode': 'manual', 'lens-position': f'{self.distance.get_value():.1f}'})
        else:
            chosen['af-mode'] = 'continuous'
        chosen['awb-enable'] = 'false' if point else 'true'
        if point:
            chosen['colour-gains'] = '<(float)%.8f,(float)%.8f>' % tuple(point[1:])
        return chosen

    @property
    def filterable(self):
        """Not in 4K, at high speeds and in Pro, as on the stock camera"""
        return not (self.manual or self.take.get_active() or self.gyro or self.fps
                    or self.normal_modes.get(self.resolution.get_selected()) == 2160)

    def look(self):
        if self.peaking and self.manual and self.mode == 'preview':
            return filters.Peaking(self.zoom_bar.zoom)
        name = self.filters[self.filter.get_selected()]
        wanted = name and self.filterable and filters.file(name).is_file()      # A52 Photo can delete its own ones
        return filters.Filter(name, self.strength.get_value()) if wanted else None

    def choose_skin(self, *_):
        self.smooth[self.lens == 'front'] = round(self.skin.get_value())
        self.adjust()

    def adjust(self, *_):
        """Pro settings and filters work at once, also in a recording."""
        self.choices(self.mode in ('idle', 'preview'))
        self.film.look = self.look()
        if self.mode in ('preview', 'recording') and self.direct:
            self.direct.set(self.settings())

    @property
    def fps(self):
        return self.fast_modes.get(self.resolution.get_selected())

    @property
    def super_slow(self):
        return self.slowest is not None and self.resolution.get_selected() == self.slowest

    @property
    def fast_label(self):
        return '1080p60 · Stereo' if self.fps == 60 else f'720p · {self.fps} fps · {self.fps//30}× slower · Silent'

    @property
    def gyro(self):
        """Recorded by the gyro recorder"""
        return not self.fps and (self.resolution.get_selected() == self.gyro_index or
                                 self.lens == 'main' and bool(self.hyperlapse))

    @property
    def super_steady(self):
        return self.lens == 'wide' and self.gyro

    def remember(self, *_):
        """Super Steady is off after a restart unless it is to be kept. As on stock"""
        try:
            if self.keep.get_active():
                KEPT.write_text(json.dumps(self.super_steady))
            else:
                KEPT.unlink(missing_ok=True)
        except OSError as error:
            print(f'Super Steady will not be kept: {error}', flush=True)

    @property
    def hyperlapse(self):
        return self.lapse_modes.get(self.resolution.get_selected(), False)

    @property
    def lapse_label(self):
        return recorder.LAPSE_LABELS[self.hyperlapse]

    def set_zoom(self, zoom):
        if self.direct:
            self.direct.magnify(zoom)
            if self.finder.spot:
                self.finder.spot = None
                self.direct.focus(None)

    def swap_lens(self, zoom):
        self.next_zoom = zoom
        other = 'main' if self.lens == 'wide' else 'wide'
        self.camera.set_selected(tuple(recorder.CAMERAS).index(other))

    def show_zoom(self):
        """Gyro, the main camera's Hyperlapse and slow motion have no zoom."""
        self.zoom_bar.lens = self.lens
        self.zoom_bar.set_visible(self.mode in ('preview', 'recording') and not self.gyro and not self.fps)
        self.zoom_bar.fixed = self.mode == 'recording'
        self.zoom_bar.keys[0].set_visible(self.lens in ('main', 'wide'))

    def aim(self, _gesture, _presses, x, y):
        """Focus and exposure follow the touched part, until it is touched again."""
        moved = math.dist(self.put, (x, y)) > 8     # GTK calls that a click too
        if self.mode in ('preview', 'recording') and self.direct and self.finder.texture and not moved:
            point = self.finder.touch(self.picture, x, y)
            if point is not False:
                self.direct.focus(point)

    def change_take(self, *_):
        if self.take.get_active():
            self.resolution.set_selected(0)
        self.adjust()
        if self.mode == 'preview':
            self.preview_status()
        elif self.mode == 'idle':
            self.status.set_text('1080p with sound · Photos and silent replay' if self.take.get_active()
                                 else 'Camera off · Microphone off')

    def change_resolution(self, *_):
        if self.mode == 'preview' and self.preview_size != self.preview_key():
            self.reconfigure()
        if self.gyro or self.fps:
            self.balance.set_selected(0)
        self.adjust()
        if self.gyro or self.fps:
            self.zoom_bar.set(1)
        self.remember()
        self.show_zoom()
        if self.mode == 'preview' or (self.fps and self.mode == 'idle'):
            self.preview_status()
        elif self.mode == 'idle':
            self.status.set_text(f'{self.lapse_label} · 1080p · Silent' if self.hyperlapse
                                 else 'Camera off · Microphone off')

    def preview_status(self):
        if self.super_slow:
            self.status.set_text('Super slow · 720p · 0.4 seconds, 32× slower · Silent\nNeeds good light.')
            return
        if self.fps:
            self.status.set_text(self.fast_label + '\n'
                                 'High speeds use Auto. Photos and gyro are off.')
            return
        if self.take.get_active():
            self.status.set_text('Single Take · Record with sound for 10 seconds')
            return
        mode = ''
        if self.gyro:
            mode = ('Experimental 1080p gyro' if self.lens == 'main' else 'Super Steady') + ' during recording · '
        if self.hyperlapse:
            mode = f'{self.lapse_label} · 1080p · '
        self.status.set_text(mode + 'Microphone off')

    def change_camera(self, *_):
        self.resolution.set_model(Gtk.StringList.new(self.modes()))
        self.resolution.set_selected(0)
        self.remember()
        zoom, self.next_zoom = self.next_zoom, 1
        self.direct = None
        self.show_zoom()
        self.zoom_bar.set(zoom)
        if self.mode == 'preview':
            self.halt()
            self.mode = 'refreshing'
            self.status.set_text('Switching camera…')
        elif self.mode == 'idle':
            self.choices(True)
            self.status.set_text('Camera off · Microphone off')

    def reconfigure(self, *_):
        # The driver applies queued controls ahead of their requested frame.
        # Start a new preview and carry that exact profile into the recording.
        if self.manual and self.preview_size == self.preview_key():
            self.adjust()
        elif self.mode == 'preview':
            self.halt()
            self.mode = 'refreshing'
            self.status.set_text('Updating preview…')

    def watch_surface(self, window):
        window.get_surface().connect('notify::state', self.surface_changed)

    def surface_changed(self, surface, _):
        if surface.get_state() & (Gdk.ToplevelState.SUSPENDED | Gdk.ToplevelState.MINIMIZED):
            self.hidden()

    def focus(self, window, _):
        if not window.is_active():
            self.hidden()

    def hidden(self, *_):
        if self.mode in ('switching', 'refreshing', 'recording', 'preview'):
            self.halt()

    def close(self, *_):
        if self.mode == 'idle':
            return False
        self.closing = True
        if self.mode not in ('recovering', 'selecting'):
            self.halt()
        return True

    def take_photo(self, *_):
        if self.mode == 'recording' and self.first is not None and self.shots and self.shots.request(self.zoom_bar.zoom, self.film.photo(), self.hold.turn):
            self.shutter.set_sensitive(False)
            self.photo_note = 'Saving photo…'

    def photo_saved(self, path):
        self.photo_note = 'Photo saved' if path else 'Photo unavailable'
        self.shutter.set_sensitive(self.mode == 'recording')

    def halt(self):
        self.cancel()
        self.shutter.set_visible(False)
        self.mode = 'stopping'
        self.choices(False)
        self.stop.set()
        self.button.set_sensitive(False)
        self.status.set_text('Finishing…')

    def press(self):
        if self.button.get_sensitive():
            self.tap()

    def wave(self):
        """Front sees an open palm. As on stock the recording starts 2 s later."""
        if self.mode == 'preview' and not self.timer and self.button.get_sensitive():
            self.left = 2
            self.button.set_label('2')
            self.timer = GLib.timeout_add(1000, self.count)

    def count(self):
        self.left -= 1
        if self.left:
            self.button.set_label(str(self.left))
            return True
        self.timer = 0
        self.tap()

    def cancel(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
            self.button.set_label('Record')

    def tap(self, *_):
        if self.timer:
            self.cancel()
        elif self.mode == 'idle':
            self.start(False)
        elif self.mode == 'preview' and self.super_slow:
            self.direct.press()
            self.mode = 'recording'
            self.choices(False)
            self.button.set_sensitive(False)
            self.status.set_text('Recording 0.4 seconds…')
        elif self.mode == 'preview':
            self.halt()
            self.mode = 'switching'
            self.status.set_text('Starting silent slow motion…' if self.fps in hfr.SLOW else
                                 'Starting silent Hyperlapse…' if self.hyperlapse
                                 else 'Starting video with microphone…')
        elif self.mode == 'recording':
            self.halt()

    def preview_key(self):
        if self.super_slow:
            return super_slow.HEIGHT
        # Keep the existing FHD preview for all 16:9 recordings.
        key = self.normal_modes.get(self.resolution.get_selected())
        return key if key in (1440, 'full') else 1080

    def start(self, recording):
        self.recovery.set_visible(False)
        self.library.set_visible(False)
        self.mode = 'recording' if recording else 'preview'
        self.stop = threading.Event()
        self.first = None
        self.frame = None
        self.peak(False)
        self.button.set_sensitive(False)
        self.choices(False)
        self.button.set_label('Stop and save' if recording else 'Record')
        self.button.add_css_class('destructive-action')
        message = 'Starting silent Hyperlapse…' if self.hyperlapse else 'Starting camera and microphone…'
        if self.fps and recording:
            self.button.set_sensitive(True)
            message = 'Starting ' + self.fast_label
        self.status.set_text(message if recording else 'Opening camera…')
        if recording:
            self.inhibitor = self.inhibit(self.window, Gtk.ApplicationInhibitFlags.IDLE,
                                          'Recording video')
        self.hold.run(True)
        if self.palm:
            self.palm.wanted = not recording and self.lens == 'front' and photo_option('palm', True)
        self.place.run(place.wanted())
        self.preview_size = self.preview_key()
        height = self.normal_modes.get(self.resolution.get_selected(), 1080) if recording else self.preview_size
        point = self.presets[self.balance.get_selected()] if self.lens == 'main' else None
        self.photo_note = ''
        self.shots = None
        if recording and self.fps:
            height = hfr.MODES[self.fps][0]
        # A recording starts with the zoom of the preview. The other sizes show another part of the sensor.
        same = self.direct and (recording or self.finder.size == recorder.MODES[height][:2])
        whole = self.direct.whole if same else None
        self.direct = None
        if not recording or not self.gyro and not self.fps:
            self.direct = camera_view.Direct(self.lend, self.lens, whole, self.zoom_bar.zoom)
            if self.manual:
                self.direct.settings, point = self.settings(), None
            self.finder = finder.Finder(self.lens == 'front', recorder.MODES[height][:2])
            self.finder.grid, self.finder.level = photo_option('grid'), self.level
            self.level.run(self.finder.grid)
        if self.super_slow:
            self.direct = super_slow.Moment(self.lend, self.stop)
        self.show_zoom()
        mirror = self.lens == 'front' and photo_option('mirror')
        if recording and not (self.fps or self.gyro or self.hyperlapse or self.take.get_active()):
            self.shots = recorder.VideoPhotos(height, self.lens, pictures(),
                                              lambda path: GLib.idle_add(self.photo_saved, path), mirror)
        threading.Thread(target=self.worker, args=(recording, height, point, self.lens,
                                                  self.gyro, self.hyperlapse, self.take.get_active(), self.fps,
                                                  self.hevc.get_active() and self.lens != 'macro' and not self.gyro and not self.hyperlapse
                                                  and not self.take.get_active(), self.direct, self.hold.turn, mirror)).start()

    def lend(self, picture):
        self.frame = picture
        GLib.idle_add(self.paint)
        if self.palm and self.palm.due:
            width, height, *planes = picture.places
            self.palm.turn = self.hold.turn
            self.palm.look(finder.read(picture.fd, height, planes), width, height, planes)

    def paint(self):
        """The camera's own picture, as soon as it is there"""
        if isinstance(self.frame, camera_view.Picture) and self.mode in ('preview', 'recording'):
            picture, self.frame = self.frame, None
            self.finder.show(finder.direct(picture), picture)
            if self.picture.get_paintable() != self.finder:
                self.picture.set_paintable(self.finder)
            self.begin()

    def begin(self):
        if self.first is None:
            self.first = time.monotonic()
            self.button.set_sensitive(True)
            self.shutter.set_visible(self.shots is not None)
            self.shutter.set_sensitive(True)
            self.choices(self.mode == 'preview')
            if self.mode == 'preview':
                self.preview_status()
            else:
                self.display()

    def display(self):
        if isinstance(self.frame, bytes) and self.mode in ('preview', 'recording'):
            frame, self.frame = self.frame, None
            width, height = (144, 256) if len(frame) == gyro_record.SIZE else (288, 512)
            self.picture.set_paintable(Gdk.MemoryTexture.new(
                width, height, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(frame), width * 3))
            self.begin()
        if self.mode == 'recording' and self.first is not None and not self.super_slow:
            elapsed = time.monotonic() - self.first
            detail = f'{self.lapse_label} · Silent' if self.hyperlapse else 'Microphone on'
            if self.fps:
                detail = self.fast_label
            if self.photo_note:
                detail += ' · ' + self.photo_note
            self.status.set_text(f'●  {int(elapsed)//60:02}:{int(elapsed)%60:02}  ·  {detail}')
            limit = 10 if self.take.get_active() else LENGTHS[self.length.get_selected()] * 60 if self.hyperlapse else 0
            if limit and elapsed >= limit:
                self.halt()
        return True

    def video_folder(self):
        folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_VIDEOS)
        return Path(folder or Path.home() / 'Videos')

    def destination(self):
        videos = self.video_folder()
        videos.mkdir(mode=0o700, parents=True, exist_ok=True)
        return videos / datetime.now().strftime('A52-%Y%m%d-%H%M%S.mp4')

    def worker(self, recording, height, point, camera, gyro, hyperlapse=False, take=False, fps=None, hevc=False,
               direct=None, turn=0, mirror=False):
        output = error = None
        try:
            def frame(data):
                self.frame = data

            if direct and (self.filter.get_visible() or self.face.get_visible()) and not isinstance(direct, super_slow.Moment):
                self.film.open()
                direct.work = self.film
            if isinstance(direct, super_slow.Moment):
                if shutil.disk_usage(self.destination().parent).free < 200_000_000:     # the moment would be lost
                    raise OSError('Not enough free space')
                recorder.configure()
                super_slow.run(recorder.MAIN, direct)
                GLib.idle_add(self.shine, False)
                if direct.pressed.is_set():
                    output = self.destination()
                    super_slow.save(direct, output, lambda part: GLib.idle_add(
                        self.status.set_text, f'Making the slow motion… {part:.0%}'),
                                    recorder.rotation(camera, self.hold.turn))
            elif recording:
                output = self.destination()
                saved = recorder.record(output, height, 10 if take else None, on_frame=direct or frame, stop=self.stop,
                                        point=point, camera=camera, stabilize=gyro, hyperlapse=hyperlapse,
                                        shots=self.shots, fps=fps, hevc=hevc, turn=turn, mirror=mirror)
                if saved is False:
                    output = None
                    error = 'Stopped before enough frames arrived to save a clip'
            else:
                recorder.configure()
                gst_run.run(recorder.source(height, point, camera=camera, crop=direct.crop) +
                            recorder.view(camera, height, True), 120, on_frame=direct, stop=self.stop)
        except recorder.InterruptedCapture:
            error = ('Silent original kept. Try Recover clip.' if hyperlapse or fps in hfr.SLOW
                     else 'Original kept with microphone audio. Try Recover clip.')
        except Exception as exc:
            error = str(exc).partition("\n")[0] or 'Camera unavailable'
        finally:
            if self.shots:
                self.shots.finish()
            if direct and direct.work:
                self.film.clear()
            GLib.idle_add(self.finished, output, error, take)

    def select_photos(self, output):
        photos = []
        warning = replay = None
        try:
            for path in single_take.save(output, pictures(), True):
                if path.suffix == '.mp4':
                    replay = path
                else:
                    photos.append(path)
        except single_take.ReplayError:
            warning = 'Replay unavailable. Original and photos saved.'
        except Exception:
            warning = 'Photo selection incomplete. Try Frames from last clip.'
        GLib.idle_add(self.finished, output, None, False, photos, warning, replay)

    def finished(self, output, error, take=False, photos=None, warning=None, replay=None):
        self.cancel()
        if self.inhibitor:
            self.uninhibit(self.inhibitor)
            self.inhibitor = 0
        self.picture.set_paintable(None)
        self.frame = None
        self.level.run(False)
        self.hold.run(False)
        self.place.run(False)
        if self.finder:
            self.finder.show(None)
            self.finder.spot = None
        self.shutter.set_visible(False)
        shots, self.shots = self.shots, None
        if self.mode in ('switching', 'refreshing') and not error and not self.closing:
            self.start(self.mode == 'switching')
            return
        if output and not error and take:
            self.mode = 'selecting'
            self.choices(False)
            self.button.set_sensitive(False)
            self.status.set_text('Video saved · Making photos and replay…')
            threading.Thread(target=self.select_photos, args=(output,)).start()
            return
        self.mode = 'idle'
        if self.palm:
            self.palm.box.close()
        self.button.remove_css_class('destructive-action')
        self.show_zoom()
        self.button.set_label('Open camera')
        self.button.set_sensitive(True)
        self.choices(True)
        self.library.set_visible(True)
        self.refresh_clips()
        # JPEGs are independent saves. Keep the latest one accessible even
        # if the movie needs recovery or the final shutter attempt failed.
        count = len(shots.saved) if shots else 0
        photo_result = ''
        if count:
            self.best.set_label('View photo')
            self.best.set_tooltip_text('View photo in Loupe')
            self.best.saved(shots.saved[-1])
            photo_result = ' · Photo saved' if count == 1 else f' · {count} photos saved'
        if shots and shots.failed:
            photo_result += ' · Photo unavailable' if shots.failed == 1 else f' · {shots.failed} photos unavailable'
        if error:
            message = 'Could not save video. ' + error[:140] if output else error[:140]
            self.status.set_text(message + photo_result)
        elif output:
            self.review.saved(output)
            self.replay.path = None
            self.replay.set_visible(False)
            if replay:
                self.replay.saved(replay)
            if photos:
                self.best.set_label('View best shot')
                self.best.set_tooltip_text('View best shot in Loupe')
                self.best.saved(photos[0])
            elif not count:
                self.best.path = None
                self.best.set_visible(False)
            message = f'Saved in {output.parent.name}\n{output.name}' + photo_result
            if photos is not None:
                kind = 'Video and replay' if replay else 'Video'
                message = f'{kind} in {output.parent.name}'
                if photos:
                    count = len(photos)
                    noun = 'photo' if count == 1 else 'photos'
                    message += f' · {count} {noun} in {photos[0].parent.name}'
                if warning:
                    message += '\n' + warning
            self.status.set_text(message)
        else:
            self.status.set_text('Camera off')
        if self.closing:
            self.window.destroy()


if __name__ == '__main__':
    raise SystemExit(Video().run())
