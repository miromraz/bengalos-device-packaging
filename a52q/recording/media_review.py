# SPDX-License-Identifier: GPL-3.0-or-later
"""Review one completed camera save without changing desktop file associations. The shutter keys of both camera apps."""
import stat

import gi
gi.require_version('GioUnix', '2.0')
from gi.repository import Gdk, Gio, GioUnix, GLib, Gtk


# Keys of a keyboard or a remote shutter, as Samsung's camera takes them
TAKE = Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_WebCam
NEARER, FARTHER = (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add), (Gdk.KEY_minus, Gdk.KEY_KP_Subtract)


def volume_keys(window, use, zoom, shoot, hold=None, let_go=None):
    """What the volume keys do while the window is in front, as on the stock camera. use() is shutter, zoom or sound.
    zoom(1) or zoom(-1) is one step. A shutter key held down calls hold(), and if that took it let_go() in the end.
    The keys above do the same as long as no menu or text field is in use.
    Gives back what to call when use() has changed."""
    volume = Gdk.KEY_AudioRaiseVolume, Gdk.KEY_AudioLowerVolume
    down = held = None

    def typing():
        focus = window.get_focus()
        return isinstance(focus, (Gtk.Editable, Gtk.TextView)) or focus and focus.get_ancestor(Gtk.Popover)

    def press(_, key, *_rest):
        nonlocal down, held
        if key in (*TAKE, *NEARER, *FARTHER) and not typing():
            if key in TAKE:
                down, held = key, None
            elif zoom:
                zoom(1 if key in NEARER else -1)
            return True
        if key not in volume or use() == 'sound':
            return False
        if use() == 'zoom':
            zoom(1 if key == volume[0] else -1)
        elif key != down:
            down, held = key, None
        elif held is None:      # It repeats
            held = bool(hold and hold())
        return True

    def release(_, key, *_rest):
        nonlocal down, held
        if key in volume and use() == 'shutter' or key in TAKE and key == down:
            taken, down, held = held, None, None
            let_go() if taken else shoot()
        elif key == Gdk.KEY_PowerOff:       # The desktop does not see this key then either
            Gio.bus_get_sync(Gio.BusType.SESSION).call(
                'org.gnome.ScreenSaver', '/org/gnome/ScreenSaver', 'org.gnome.ScreenSaver', 'Lock', None, None,
                Gio.DBusCallFlags.NONE, 2000, None, None)

    keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
    keys.connect('key-pressed', press)
    keys.connect('key-released', release)
    window.add_controller(keys)

    def front(*_):
        nonlocal down, held
        if window.is_active():      # Asked for earlier, the desktop keeps the keys
            surface = window.get_surface()
            surface.restore_system_shortcuts() if use() == 'sound' else surface.inhibit_system_shortcuts(None)
        else:                       # The release goes to another window
            taken, down, held = held, None, None
            if taken:
                let_go()

    window.connect('notify::is-active', front)
    return front


class Review(Gtk.Button):
    def __init__(self, label, viewer, desktop_id):
        super().__init__(label=label, visible=False, halign=Gtk.Align.CENTER)
        self.viewer = viewer
        self.desktop_id = desktop_id
        self.path = None
        self.set_tooltip_text(f'{label} in {viewer}')
        self.set_size_request(-1, 44)

    def saved(self, path):
        self.path = path
        self.set_visible(True)

    def available(self, status):
        if self.path is None:
            return False
        try:
            if not stat.S_ISREG(self.path.lstat().st_mode):
                raise FileNotFoundError
        except OSError:
            status.set_text('File unavailable. It may have moved or been deleted.')
            self.set_visible(False)
            self.path = None
            return False
        return True

    def open_saved(self, window, status):
        if not self.available(status):
            return
        try:
            viewer = GioUnix.DesktopAppInfo.new(self.desktop_id)
            context = window.get_display().get_app_launch_context()
            if viewer and viewer.launch([Gio.File.new_for_path(str(self.path))], context):
                return
        except (GLib.Error, TypeError):
            # Some PyGObject releases raise TypeError for a missing desktop entry.
            pass
        status.set_text(f'Could not start {self.viewer}. Find the file in {self.path.parent.name}.')
