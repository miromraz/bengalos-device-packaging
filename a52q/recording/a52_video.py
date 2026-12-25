#!/usr/bin/env python3
"""Portrait video recorder for the Galaxy A52 4G."""
from datetime import datetime
from pathlib import Path
import threading
import time

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
from gi.repository import Gdk, GLib, Gtk

from frame_picker import FramePicker
import gst_run
import recorder
import white_balance


class Video(Gtk.Application):
    def __init__(self):
        super().__init__(application_id='org.a52q.Video')
        self.window = None
        self.tuning, points = white_balance.prepare()
        self.presets = [None, *points]
        self.mode = 'idle'
        self.stop = None
        self.frame = None
        self.closing = False
        self.inhibitor = 0
        self.last_clip = None

    def do_activate(self):
        if self.window:
            self.window.present()
            return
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
        self.resolution = Gtk.DropDown.new_from_strings(['1080p', '4K'])
        self.resolution.set_tooltip_text('Video resolution')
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
            ['Auto'] + [f'≈ {ct} K' for ct, _, _ in self.presets[1:]])
        self.balance.set_tooltip_text('White balance for preview and video')
        self.balance.connect('notify::selected', self.reconfigure)
        self.balance_row = row = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
        row.append(Gtk.Label(label='White balance'))
        row.append(self.balance)
        row.set_visible(len(self.presets) > 1)
        body.append(row)
        self.picture = Gtk.Picture(vexpand=True, can_shrink=True)
        self.picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        self.status = Gtk.Label(label='Rear camera · Microphone off', wrap=True,
                                justify=Gtk.Justification.CENTER)
        self.button = Gtk.Button(label='Open camera', halign=Gtk.Align.CENTER)
        self.button.set_size_request(180, 56)
        self.button.add_css_class('pill')
        self.button.connect('clicked', self.tap)
        for widget in (self.picture, self.status, self.button):
            body.append(widget)
        self.library = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        self.browse = Gtk.Button(label='Open video')
        self.browse.set_tooltip_text('Save a photo from a video')
        self.browse.connect('clicked', self.choose_clip)
        self.last = Gtk.Button(label='Frames from last clip')
        self.last.set_visible(False)
        self.last.connect('clicked', lambda *_: self.open_clip(self.last_clip))
        for button in (self.browse, self.last):
            button.set_size_request(-1, 44)
            self.library.append(button)
        body.append(self.library)
        self.window.set_child(body)
        self.window.present()
        GLib.timeout_add(60, self.display)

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

    def choices(self, enabled):
        main = self.lens == 'main'
        self.camera.set_sensitive(enabled)
        self.resolution.set_sensitive(enabled and main)
        self.balance_row.set_visible(main and len(self.presets) > 1)
        self.balance.set_sensitive(enabled and main)

    def change_camera(self, *_):
        if self.lens != 'main':
            self.resolution.set_selected(0)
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
        if self.mode == 'preview':
            self.halt()
            self.mode = 'refreshing'
            self.status.set_text('Updating white balance…')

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
        self.halt()
        return True

    def halt(self):
        self.mode = 'stopping'
        self.choices(False)
        self.stop.set()
        self.button.set_sensitive(False)
        self.status.set_text('Finishing…')

    def tap(self, *_):
        if self.mode == 'idle':
            self.start(False)
        elif self.mode == 'preview':
            self.halt()
            self.mode = 'switching'
            self.status.set_text('Starting video with microphone…')
        elif self.mode == 'recording':
            self.halt()

    def start(self, recording):
        self.library.set_visible(False)
        self.mode = 'recording' if recording else 'preview'
        self.stop = threading.Event()
        self.first = None
        self.frame = None
        self.button.set_sensitive(False)
        self.choices(False)
        self.button.set_label('Stop and save' if recording else 'Record')
        self.button.add_css_class('destructive-action')
        self.status.set_text('Starting camera and microphone…' if recording else 'Opening camera…')
        if recording:
            self.inhibitor = self.inhibit(self.window, Gtk.ApplicationInhibitFlags.IDLE,
                                          'Recording video')
        height = (1080, 2160)[self.resolution.get_selected()]
        point = self.presets[self.balance.get_selected()] if self.lens == 'main' else None
        threading.Thread(target=self.worker, args=(recording, height, point, self.lens)).start()

    def display(self):
        if self.frame and self.mode in ('preview', 'recording'):
            frame, self.frame = self.frame, None
            self.picture.set_paintable(Gdk.MemoryTexture.new(
                288, 512, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(frame), 288 * 3))
            if self.first is None:
                self.first = time.monotonic()
                self.button.set_sensitive(True)
                self.choices(self.mode == 'preview')
                self.status.set_text('Microphone off · Up to 60 seconds')
        if self.mode == 'recording' and self.first is not None:
            elapsed = time.monotonic() - self.first
            self.status.set_text(f'●  {int(elapsed)//60:02}:{int(elapsed)%60:02}  ·  Microphone on')
            if elapsed >= 60:
                self.halt()
        return True

    def destination(self):
        folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_VIDEOS)
        videos = Path(folder or Path.home() / 'Videos')
        videos.mkdir(mode=0o700, parents=True, exist_ok=True)
        return videos / datetime.now().strftime('A52-%Y%m%d-%H%M%S.mp4')

    def worker(self, recording, height, point, camera):
        output = error = None
        try:
            def frame(data):
                self.frame = data

            if recording:
                output = self.destination()
                recorder.record(output, height, 60, on_frame=frame, stop=self.stop, point=point, camera=camera)
            else:
                recorder.configure()
                gst_run.run(recorder.source(1080, point, camera=camera) + recorder.preview(camera), 120,
                            on_frame=frame, stop=self.stop)
        except Exception as exc:
            error = str(exc).partition("\n")[0] or 'Camera unavailable'
        finally:
            GLib.idle_add(self.finished, output, error)

    def finished(self, output, error):
        if self.inhibitor:
            self.uninhibit(self.inhibitor)
            self.inhibitor = 0
        self.picture.set_paintable(None)
        self.frame = None
        if self.mode in ('switching', 'refreshing') and not error and not self.closing:
            self.start(self.mode == 'switching')
            return
        self.mode = 'idle'
        self.button.remove_css_class('destructive-action')
        self.button.set_label('Open camera')
        self.button.set_sensitive(True)
        self.choices(True)
        self.library.set_visible(True)
        if error:
            self.status.set_text('Could not save video. ' + error[:140] if output else error[:140])
        elif output:
            self.last_clip = output
            self.last.set_visible(True)
            self.status.set_text(f'Saved in {output.parent.name}\n{output.name}')
        else:
            self.status.set_text('Camera off')
        if self.closing:
            self.window.destroy()


if __name__ == '__main__':
    raise SystemExit(Video().run())
