#!/usr/bin/env python3
"""The controls of A52 Video with a camera that only takes notes. Needs a display."""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as Fake

here = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(here / 'recording'), str(here / 'photos')]
os.environ['XDG_CONFIG_HOME'] = folder = tempfile.mkdtemp()
import a52_video
from a52_video import GLib, super_slow

lamp = a52_video.LAMP = Path(folder) / 'lamp'
a52_video.hfr.available = lambda *_: True
a52_video.threading.Thread = lambda **_: Fake(start=lambda: None)
app = a52_video.Video()
app.set_application_id('org.a52q.Video.Test')
app.register(None)
app.do_activate()
app.stop = a52_video.threading.Event()
touches, moments = [], []


def preview():
    app.mode, app.timer = 'preview', 0
    app.preview_size = app.preview_key()
    app.direct = Fake(focus=touches.append, set=lambda _: None, magnify=lambda _: None, press=lambda: moments.append(app.mode))
    app.finder = Fake(texture=True, touch=lambda _, x, y: (x, y), spot=None, show=lambda *_: None)
    app.button.set_sensitive(True)
    app.choices(True)


# A finger that moves on is no touch.
preview()
app.put = 100, 100
app.aim(None, 1, 103, 102)
app.aim(None, 1, 100, 300)
assert touches == [(103, 102)]

# Other sizes need another viewfinder, in Pro too.
app.pro.set_visible(True)
a52_video.PRO = a52_video.PRO or (1, 1)
app.pro.set_active(True)
preview()
assert app.manual
app.resolution.set_selected(next(i for i, key in app.normal_modes.items() if key == 1440))
assert app.mode == 'refreshing', app.mode
app.pro.set_active(False)
app.mode = 'idle'

# Super slow: the lamp is on before it starts, and nothing can be changed until the clip is there.
app.resolution.set_selected(app.slowest)
preview()
app.lamp.set_active(True)
assert lamp.read_text() == '8'
app.tap()
assert moments == ['preview'] and app.mode == 'recording'
assert not app.resolution.get_sensitive() and lamp.read_text() == '8'
app.shine(False)
assert lamp.read_text() == '0'
app.resolution.set_selected(0)

# A lamp that fails must not keep the microphone on.
app.mode = 'recording'
app.choices(False)
assert app.lit
lamp.unlink()
lamp.mkdir()
app.stop.clear()
app.halt()
assert app.stop.is_set()

# An error ends the countdown of the palm.
preview()
app.timer = GLib.timeout_add(1000, app.count)
app.finished(None, 'Camera unavailable')
assert not app.timer and app.mode == 'idle'
print('ok')
