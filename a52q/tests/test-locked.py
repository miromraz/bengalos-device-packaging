#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The camera above the lock screen: nothing from before can be seen and nothing else opens. Without a lock screen and camera. Needs a display and ffmpeg."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

own = tempfile.TemporaryDirectory()
os.environ['XDG_DATA_HOME'] = os.environ['XDG_CONFIG_HOME'] = os.environ['XDG_RUNTIME_DIR'] = own.name
sys.path[:0] = [str(Path(__file__).resolve().parent.parent / part) for part in ('photos', 'recording')]
import a52_photo as photo
import locked
from gi.repository import Gio, GLib, Gtk

work = Path(own.name)
old, *new = [work / name for name in ('A52-old.jpg', 'A52-1.jpg', 'A52-2.mp4', 'A52-3.jpg')]
for path, size in zip((old, *new), ('320x180', '160x160', '320x160', '640x480')):
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'color=red:s={size}:r=10', *(['-t', '0.2', '-pix_fmt', 'yuv420p'] if path.suffix == '.mp4' else ['-frames:v', '1']), path], check=True)
photo.pictures = photo.videos = lambda: work
photo.VIDEO = Gio.AppInfo.get_all()[0].get_id()
photo.LOCKED, raised = True, []
photo.OPTIONS.write_text('{"shape": "1:1", "timer": 0, "grid": true, "row": null, "words": "Mine"}')
locked.raise_above = lambda window, leave: raised.append((window, leave))


def wait(done, seconds=10):
    until = time.monotonic() + seconds
    while not done() and time.monotonic() < until:
        GLib.MainContext.default().iteration(False)
        time.sleep(.005)
    assert done()


def tree(widget):
    yield widget
    child = widget.get_first_child()
    while child:
        yield from tree(child)
        child = child.get_next_sibling()


app = photo.Photo()
assert app.get_flags() & Gio.ApplicationFlags.NON_UNIQUE       # the one behind the lock screen stays
app.open_preview = lambda *_: None
app.register()
app.activate()
assert raised[0][0] is app.window
assert app.options['grid'] and app.options['row'] == photo.ROW      # one that makes no sense does not take the others with it
app.review.look()
time.sleep(.3)
wait(lambda: not GLib.MainContext.default().pending())
assert app.review.path is None and not app.review.get_visible()                 # not the old one
assert app.codes is None and 'Video' not in app.modes()
assert not any(isinstance(w, (Gtk.Entry, Gtk.TextView)) and w.get_editable() and w.get_visible() for w in tree(app.menu))       # nowhere to paste
words = {w.get_label() for w in tree(app.menu) if isinstance(w, Gtk.Button)}
assert not words & {'From a picture', 'Modes', 'Filters'} and 'HEIF' in words
assert not any(w.get_visible() for w in tree(app.menu) if isinstance(w, Gtk.Button) and w.get_label() == 'Reset settings')

for path in new:
    app.review.saved(path)
app.view_photo()
high = lambda: app.taken.get_paintable() and app.taken.get_paintable().get_intrinsic_height()     # all 1600 wide
wait(lambda: high() == 1200)
loads, load = [], app.taken.load
app.taken.load = lambda path: loads.append(path) or load(path)
for way, want, count in ((-90, 1200, 0), (90, 800, 1), (90, 1600, 2), (90, 1600, 2), (-90, 800, 3)):     # a swipe to the right goes back, there is nothing before the first
    app.taken.moved(None, way, 0)
    wait(lambda: high() == want)
    assert len(loads) == count
app.taken.moved(None, 25, 0)        # neither
assert app.taken.get_visible()
app.taken.moved(None, 2, 0)
assert not app.taken.get_visible() and high() is None
new[2].unlink()
app.review.open_saved = None        # the gallery
app.view_photo()                    # another program took it away
assert not app.taken.get_visible()

app.mode, app.halt = 'processing', lambda *_: setattr(app, 'mode', 'stop')
app.leave()                         # unlocked while a photo is being saved
assert app.closing and not app.window.get_visible() and app.get_windows()
app.finished(None)
wait(lambda: not app.get_windows())
print('PASS locked', flush=True)
os._exit(0)
