#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Portrait viewfinder and shutter for the installed A52 still camera."""
from datetime import datetime
import os
from pathlib import Path
import subprocess
import threading
import time

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
from gi.repository import Gdk, GLib, Gtk

import gst_run
from media_review import Review

COMMAND = Path.home() / '.local/bin/a52-photo'
LENSES = {
    'main': 'cci@ac4a000/i2c-bus@0/camera@2d',
    'front': 'cci@ac4b000/i2c-bus@0/camera@1a',
    'wide': 'cci@ac4a000/i2c-bus@1/camera@2d',
    'macro': 'cci@ac4b000/i2c-bus@0/camera@3f',
}
# Label, preview lens, optional JPEG helper mode. Keep native as the default.
CHOICES = (('Main · 64 MP', 'main', None),
           ('Front · 32 MP', 'front', None),
           ('Main Photo · 16 MP', 'main', 'photo'),
           ('Main Night · 16 MP', 'main', 'night'))
HDR_SERVICE = Path('/usr/lib/systemd/system/a52q-mf@.service.d/50-a52q-hdr.conf')
if HDR_SERVICE.is_file():
    CHOICES += (('Main HDR · 16 MP', 'main', 'hdr'),)
if Path(__file__).with_name('libpanorama.so').is_file():
    import panorama
    CHOICES += (('Main Panorama', 'main', 'panorama'),)
CHOICES += (('Ultra-wide · 12 MP', 'wide', None),
            ('Macro · 5 MP', 'macro', None))
WIDTH, HEIGHT = 360, 480


def sweep_view():
    path = '/base/soc@0/' + LENSES['main']
    return f'''libcamerasrc camera-name="{path}" !
        video/x-raw,format=NV12,width=1920,height=1088,framerate=30/1 !
        queue leaky=downstream max-size-buffers=1 max-size-bytes=0 !
        videorate drop-only=true ! video/x-raw,framerate=6/1 ! videocrop bottom=8 !
        videoconvert ! video/x-raw,format=RGB !
        videoflip video-direction=90r ! appsink name=view sync=false drop=true
        max-buffers=1 wait-on-eos=false'''


def viewfinder(lens):
    path = '/base/soc@0/' + LENSES[lens]
    rotate = '90r' if lens != 'front' else '90l ! videoflip video-direction=horiz'
    return f'''libcamerasrc camera-name="{path}" !
        video/x-raw,format=NV12,width=1440,height=1080,framerate=30/1 !
        queue leaky=downstream max-size-buffers=1 ! videorate drop-only=true !
        video/x-raw,framerate=12/1 ! videoconvertscale !
        video/x-raw,format=RGB,width={HEIGHT},height={WIDTH},pixel-aspect-ratio=1/1 !
        videoflip video-direction={rotate} ! appsink name=view sync=false drop=true
        max-buffers=1 wait-on-eos=false'''


def pictures():
    folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES)
    return Path(folder or Path.home() / 'Pictures') / 'A52 Photo'


def save(lens, mode=None):
    folder = pictures()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    prefix = f'{lens}-{mode}' if mode else lens
    name = datetime.now().strftime(f'A52-{prefix}-%Y%m%d-%H%M%S-%f.jpg')
    output = folder / name
    # The helper bounds the camera and encoder separately and cleans its scratch.
    args = [COMMAND, '--camera', lens]
    if mode:
        args.extend(['--mode', mode])
    subprocess.run([*args, output], check=True, stdout=subprocess.DEVNULL)
    return output


class Photo(Gtk.Application):
    def __init__(self):
        super().__init__(application_id='org.a52q.Photo')
        self.window = None
        self.mode = 'idle'
        self.closing = False
        self.sweep = None
        self.frame = None
        self.last = None

    def do_activate(self):
        if self.window:
            self.window.present()
            return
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
        self.window.set_titlebar(bar)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_bottom(16)
        box.set_margin_start(10)
        box.set_margin_end(10)
        self.preview = Gtk.Picture(vexpand=True, can_shrink=True)
        self.preview.set_content_fit(Gtk.ContentFit.CONTAIN)
        self.status = Gtk.Label(label='Hold upright · Flash off', wrap=True,
                                justify=Gtk.Justification.CENTER)
        self.shutter = Gtk.Button(label='Open camera', halign=Gtk.Align.CENTER)
        self.shutter.set_size_request(192, 56)
        self.shutter.add_css_class('pill')
        self.shutter.add_css_class('suggested-action')
        self.shutter.connect('clicked', self.tap)
        self.review = Review('View photo', 'Loupe', 'org.gnome.Loupe.desktop')
        self.review.connect('clicked', self.view_photo)
        for widget in (self.preview, self.status, self.shutter, self.review):
            box.append(widget)
        self.window.set_child(box)
        self.window.present()
        GLib.timeout_add(60, self.display)

    def view_photo(self, *_):
        if self.mode == 'idle' and not self.closing:
            self.review.open_saved(self.window, self.status)

    def watch(self, window):
        window.get_surface().connect('notify::state', self.surface)

    def surface(self, surface, *_):
        if surface.get_state() & (Gdk.ToplevelState.SUSPENDED | Gdk.ToplevelState.MINIMIZED):
            self.hidden()

    def focus(self, window, *_):
        if not window.is_active():
            self.hidden()

    def hidden(self, *_):
        if self.mode in ('preview', 'switch', 'shutter', 'sweep'):
            self.halt('stop', 'Closing camera…')

    def close(self, *_):
        if self.mode == 'idle':
            return False
        self.closing = True
        self.hidden()
        return True

    def controls(self, enabled):
        self.shutter.set_sensitive(enabled)
        self.lens.set_sensitive(enabled)

    def switch(self, *_):
        if self.mode == 'preview':
            _, lens, mode = CHOICES[self.lens.get_selected()]
            if lens == self.camera and 'panorama' not in (mode, self.capture_mode):
                # All Main still modes use the same live stream.
                self.capture_mode = mode
            else:
                self.halt('switch', 'Switching camera…')

    def halt(self, mode, text):
        self.mode = mode
        self.controls(False)
        self.status.set_text(text)
        self.stop.set()

    def tap(self, *_):
        if not self.shutter.get_sensitive() or self.closing:
            return
        if self.mode == 'idle':
            self.open_preview()
        elif self.mode == 'sweep':
            self.halt('stitch', 'Finishing sweep…')
        elif self.mode == 'preview' and self.fresh() and self.capture_mode == 'panorama':
            self.mode = 'sweep'
            self.lens.set_sensitive(False)
            self.shutter.set_label('Finish')
            self.started = time.monotonic()
            self.collecting.set()
        elif self.mode == 'preview' and self.fresh():
            self.halt('shutter', 'Hold still…')

    def open_preview(self):
        self.sweep = None
        self.review.set_visible(False)
        self.controls(False)
        _, self.camera, self.capture_mode = CHOICES[self.lens.get_selected()]
        self.stop = threading.Event()
        self.last = self.frame = None
        self.mode = 'preview'
        self.status.set_text('Opening camera…')
        self.collecting = threading.Event()
        self.shutter.set_label('Start sweep' if self.capture_mode == 'panorama' else 'Take photo')
        threading.Thread(target=self.worker, args=(False,)).start()

    def worker(self, capture):
        output = text = None
        try:
            if capture:
                if self.capture_mode == 'panorama':
                    output = self.sweep.save(pictures())
                else:
                    output = save(self.camera, self.capture_mode)
                text = 'Saved in ' + output.parent.name + '\n' + output.name
            else:
                os.environ['LIBCAMERA_CAMSS_CAMERAS'] = 'front,uw,macro'
                os.environ['LIBCAMERA_CAMSS_FRAME_DURATION'] = '1'
                if self.capture_mode == 'panorama':
                    self.sweep = panorama.Sweep()
                    gst_run.run(sweep_view(), 120, on_frame=self.sweep_frame, stop=self.stop,
                                frame_bytes=panorama.W * panorama.H * 3)
                else:
                    gst_run.run(viewfinder(self.camera), 120, on_frame=self.update,
                                stop=self.stop, frame_bytes=WIDTH * HEIGHT * 3)
        except Exception as exc:
            print(type(exc).__name__, str(exc).splitlines()[:1], flush=True)
            text = ('Could not save. Check free space and close other camera apps.'
                    if capture else 'Preview unavailable. Close other camera apps and try again.')
            if capture and self.capture_mode == 'hdr':
                text = 'HDR could not save. Try Photo or Night instead.'
        GLib.idle_add(self.finished, text, output)

    def sweep_frame(self, pixels):
        if self.collecting.is_set() and not self.stop.is_set():
            self.sweep.observe(pixels)
        self.update(panorama.preview(pixels))

    def update(self, pixels):
        self.frame = (time.monotonic(), pixels)

    def fresh(self):
        return self.last is not None and time.monotonic() - self.last < 1

    def display(self):
        if self.mode in ('preview', 'sweep'):
            frame = self.frame
            if frame and self.last != frame[0]:
                self.last, data = frame
                width, height = (288, 512) if self.capture_mode == 'panorama' else (WIDTH, HEIGHT)
                self.preview.set_paintable(Gdk.MemoryTexture.new(
                    width, height, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(data), width * 3))
                self.lens.set_sensitive(self.mode == 'preview')
            if self.mode == 'sweep':
                count = len(self.sweep.frames)
                self.status.set_text(f'{count} / {panorama.LIMIT} · {self.sweep.hint}')
                if count == panorama.LIMIT or time.monotonic() - self.started >= 30:
                    self.halt('stitch', 'Finishing sweep…')
                return True
            if self.last is not None:
                fresh = self.fresh()
                self.shutter.set_sensitive(fresh)
                hint = 'HDR · Hold still in good light' if self.capture_mode == 'hdr' else 'Hold upright · Flash off'
                if self.capture_mode == 'panorama':
                    hint = 'Hold upright · Turn slowly after Start'
                if self.camera == 'macro':
                    hint = 'Hold about 4 cm away in good light'
                self.status.set_text(hint if fresh else 'Waiting for preview…')
        return True

    def finished(self, text, output=None):
        self.preview.set_paintable(None)
        self.last = self.frame = None
        if not text and not self.closing and self.window.is_active():
            if self.mode == 'switch':
                self.open_preview()
                return
            if self.mode == 'stitch':
                if len(self.sweep.frames) < 2:
                    text = 'No overlap found. Turn slowly in good light.'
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
        self.sweep = None
        self.mode = 'idle'
        self.shutter.set_label('Open camera')
        self.controls(True)
        if output:
            self.review.saved(output)
        else:
            self.review.set_visible(self.review.path is not None)
        self.status.set_text(text or 'Camera off')
        if self.closing:
            self.window.close()


if __name__ == '__main__':
    raise SystemExit(Photo().run())
