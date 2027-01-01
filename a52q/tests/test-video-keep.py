#!/usr/bin/env python3
"""A52 Video remembers Super Steady only if told so. Needs a display, no camera."""
import os
from pathlib import Path
import sys
import tempfile

here = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(here / 'recording'), str(here / 'photos')]
os.environ['XDG_CONFIG_HOME'] = tempfile.mkdtemp()
import a52_video
from a52_video import KEPT, recorder

a52_video.gyro_record.available = lambda lens='main': lens in ('main', 'wide')
a52_video.Video.set_application_id(a := a52_video.Video(), 'org.a52q.Video.Test')
a.register(None)


def start():
    app = a
    if app.window:
        app.window.destroy()
        app.window = None
    app.do_activate()
    return app


def choose(app, lens, steady=False):
    app.camera.set_selected(tuple(recorder.CAMERAS).index(lens))
    app.resolution.set_selected(app.gyro_index if steady else 0)


app = start()
assert app.lens == 'main' and not app.keep.get_visible()
choose(app, 'wide', True)
assert app.super_steady and app.keep.get_visible() and not app.keep.get_active()
app = start()
assert app.lens == 'main', 'not kept unless told so'
choose(app, 'wide', True)
app.keep.set_active(True)
assert KEPT.read_text() == 'true'
app = start()
assert app.super_steady and app.keep.get_visible() and app.keep.get_active()
choose(app, 'wide')
assert not app.super_steady and KEPT.read_text() == 'false'
app = start()
assert app.lens == 'main', 'it was off'
choose(app, 'wide', True)
app.camera.set_selected(0)
assert KEPT.read_text() == 'false'
choose(app, 'wide', True)
app.keep.set_active(False)
assert not KEPT.exists()
print('ok')
