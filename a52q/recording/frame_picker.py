"""Choose a video frame in a separate window. Camera and microphone stay off."""
from pathlib import Path
import threading

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk

from frames import Frames, save_photo


def pictures():
    folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES)
    return Path(folder or Path.home() / 'Pictures') / 'A52 Video'


class FramePicker(Gtk.Window):
    def __init__(self, parent, path):
        super().__init__(title='Save a video frame', transient_for=parent, modal=True,
                         destroy_with_parent=True, default_width=360, default_height=640)
        self.closed = False
        self.busy = False
        self.pending = False
        self.debounce = None
        self.video = self.photo = None
        self.connect('close-request', self.close_picker)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                      margin_top=12, margin_bottom=16, margin_start=14, margin_end=14)
        self.view = Gtk.Picture(vexpand=True, can_shrink=True)
        self.view.set_content_fit(Gtk.ContentFit.CONTAIN)
        self.info = Gtk.Label(label='Reading video…', wrap=True, justify=Gtk.Justification.CENTER)
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 1, 1)
        self.scale.set_round_digits(0)
        self.scale.set_draw_value(False)
        self.scale.set_sensitive(False)
        self.scale.set_tooltip_text('Video frame')
        self.scale.connect('value-changed', self.changed)
        controls = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER)
        self.previous = Gtk.Button.new_from_icon_name('go-previous-symbolic')
        self.next = Gtk.Button.new_from_icon_name('go-next-symbolic')
        self.previous.set_tooltip_text('Previous frame')
        self.next.set_tooltip_text('Next frame')
        self.previous.connect('clicked', lambda *_: self.scale.set_value(self.index - 1))
        self.next.connect('clicked', lambda *_: self.scale.set_value(self.index + 1))
        self.save = Gtk.Button(label='Save photo')
        self.save.add_css_class('suggested-action')
        self.save.connect('clicked', self.save_frame)
        for button in (self.previous, self.save, self.next):
            button.set_sensitive(False)
            button.set_size_request(50, 50)
            controls.append(button)
        for widget in (self.view, self.info, self.scale, controls):
            box.append(widget)
        self.set_child(box)
        self.run(lambda: Frames(path), self.loaded)

    @property
    def index(self):
        return round(self.scale.get_value())

    def close_picker(self, *_):
        self.closed = True
        self.photo = None
        if self.debounce is not None:
            GLib.source_remove(self.debounce)
            self.debounce = None
        return False

    def run(self, work, done):
        def worker():
            try:
                result, error = work(), None
            except Exception as exc:
                result, error = None, str(exc).splitlines()[0][:130] if str(exc) else 'Operation failed'
            GLib.idle_add(complete, result, error)

        def complete(result, error):
            self.busy = False
            if not self.closed:
                done(result, error)

        self.busy = True
        threading.Thread(target=worker, daemon=True).start()

    def loaded(self, video, error):
        if error:
            self.info.set_text(error)
            return
        self.video = video
        self.scale.set_range(0, max(1, len(video.pts) - 1))
        self.scale.set_sensitive(len(video.pts) > 1)
        self.changed()

    def changed(self, *_):
        if not self.video or self.closed:
            return
        self.photo = None
        self.save.set_sensitive(False)
        self.previous.set_sensitive(self.index > 0)
        self.next.set_sensitive(self.index < len(self.video.pts) - 1)
        self.info.set_text(self.position() + '\nLoading…')
        if self.debounce is not None:
            GLib.source_remove(self.debounce)
        self.debounce = GLib.timeout_add(100, self.render)

    def position(self):
        return (f'{self.index+1} / {len(self.video.pts)}   ·   '
                f'{self.video.seconds(self.index):.3f} s')

    def render(self):
        self.debounce = None
        if self.closed:
            return False
        if self.busy:
            self.pending = True
            return False
        self.pending = False
        index = self.index

        def decode():
            data = self.video.jpeg(index)
            stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data))
            preview = GdkPixbuf.Pixbuf.new_from_stream_at_scale(stream, 720, 1280, True)
            return data, preview

        def ready(result, error):
            if index == self.index and self.debounce is None:
                if error:
                    self.view.set_paintable(None)
                    self.info.set_text(error)
                else:
                    self.photo, preview = result
                    self.view.set_paintable(Gdk.Texture.new_for_pixbuf(preview))
                    self.info.set_text(self.position() + f'\n{self.video.width} × {self.video.height}')
                    self.save.set_sensitive(True)
            if self.pending and self.debounce is None and index != self.index:
                self.render()

        self.run(decode, ready)
        return False

    def save_frame(self, *_):
        if self.photo is None or self.busy:
            return
        index, data = self.index, self.photo
        self.save.set_sensitive(False)
        self.info.set_text('Saving photo…')

        def saved(path, error):
            if index == self.index and self.debounce is None:
                self.info.set_text(error or f'Saved in {path.parent.name}\n{path.name}')
                self.save.set_sensitive(True)
            if self.pending and self.debounce is None:
                self.render()

        self.run(lambda: save_photo(pictures(), self.video.path, index, data), saved)
