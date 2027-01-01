# SPDX-License-Identifier: GPL-3.0-or-later
"""
The camera above the lock screen, as on stock: two presses of the power key open it on a locked phone. It shows only what was taken since
then, and nothing of it opens another program. Phosh's lock screen is a layer of the compositor, so this window is one too, a later one.
"""
import threading

import gi
gi.require_version('Gtk', '4.0')
from gi.repository import Gio, GLib, Gtk

BAR = 32        # the row of the front camera's hole


def raise_above(window, leave):
    """Before the window is shown. leave() is called when the screen goes dark and when the phone is unlocked."""
    gi.require_version('Gtk4LayerShell', '1.0')
    from gi.repository import Gtk4LayerShell as Layer
    Layer.init_for_window(window)
    Layer.set_namespace(window, 'a52-camera')
    Layer.set_layer(window, Layer.Layer.OVERLAY)
    for edge in Layer.Edge.LEFT, Layer.Edge.RIGHT, Layer.Edge.TOP, Layer.Edge.BOTTOM:
        Layer.set_anchor(window, edge, True)
    Layer.set_margin(window, Layer.Edge.TOP, BAR)
    Layer.set_exclusive_zone(window, -1)
    Layer.set_keyboard_mode(window, Layer.KeyboardMode.EXCLUSIVE)
    window.connect('enable-debugging', lambda *_: window.stop_emission_by_name('enable-debugging'))     # GTK's inspector can do anything
    for bus, sender, interface, signal, about, over in (
            (Gio.BusType.SESSION, None, 'org.gnome.ScreenSaver', 'ActiveChanged', None, lambda dark: dark),
            (Gio.BusType.SYSTEM, 'org.freedesktop.login1', 'org.freedesktop.DBus.Properties', 'PropertiesChanged', 'org.freedesktop.login1.Session',
             lambda _, changed, __: changed.get('LockedHint') is False)):
        bus = Gio.bus_get_sync(bus)
        bus.signal_subscribe(sender, interface, signal, None, about, Gio.DBusSignalFlags.NONE,
                             lambda _bus, _sender, _path, _interface, _signal, values, over: over(*values.unpack()) and leave(), over)
        window.connect('destroy', lambda _, bus: None, bus)     # a bus that nobody holds sends nothing


class Taken(Gtk.Picture):
    """The files one after another over the viewfinder. A swipe goes to the next or the one before, a touch ends it. load(path) gives a texture or None."""
    def __init__(self, load):
        super().__init__(visible=False, content_fit=Gtk.ContentFit.CONTAIN)
        self.load, self.files, self.at = load, (), 0
        self.add_css_class('taken')
        finger = Gtk.GestureDrag()
        finger.connect('drag-end', self.moved)
        self.add_controller(finger)

    def open(self, files):
        self.files, self.at = files, len(files) - 1
        self.set_visible(True)
        self.turn(0)

    def moved(self, _gesture, x, _y):
        if abs(x) > 40:
            self.turn(1 if x < 0 else -1)
        elif abs(x) < 10:
            self.set_visible(False)
            self.set_paintable(None)

    def turn(self, step):
        before, self.at = self.at, max(0, min(len(self.files) - 1, self.at + step))
        if step and self.at == before:
            return
        threading.Thread(target=lambda path: GLib.idle_add(self.show_file, path, self.load(path)), args=(self.files[self.at],), daemon=True).start()

    def show_file(self, path, texture):
        if self.get_visible() and path == self.files[self.at]:
            self.set_paintable(texture)
