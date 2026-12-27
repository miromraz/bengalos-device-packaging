# SPDX-License-Identifier: GPL-3.0-or-later
"""Review one completed camera save without changing desktop file associations."""
import stat

import gi
gi.require_version('GioUnix', '2.0')
from gi.repository import Gio, GioUnix, GLib, Gtk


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
