#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""The location tags of A52 Photo with a stand-in for the desktop's location service. Needs no position."""
from pathlib import Path
import sys
from types import SimpleNamespace as Fake

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'photos'))
from gi.repository import Gio, GLib
import place

asked, stopped, told = [], [], []


def service(north, east, height):
    at = Fake(latitude=north, longitude=east, altitude=height, timestamp=GLib.Variant('(tt)', (1798707600, 0)))
    return Fake(get_location=lambda: Fake(props=at), get_client=lambda: Fake(call_stop=lambda *_: stopped.append(north)))


def finish(result):
    if isinstance(result, Exception):
        raise result
    return result


place.Geoclue = Fake(AccuracyLevel=Fake(EXACT=8), Simple=Fake(new=lambda *args: asked.append(args), new_finish=finish))
here = place.Place(told.append)
here.run(False)
assert here.now() is None and not asked
here.run(True)
here.run(True)
assert len(asked) == 1 and here.now() is None, 'asks once, and there is no position yet'
here.found(None, service(49.5, 13.25, 310.0))
assert here.now() == (49.5, 13.25, 310.0, 1798707600)
here.run(False)
assert stopped == [49.5] and here.now() is None and asked[0][2].is_cancelled()
here.found(None, service(1, 1, 0))
assert stopped == [49.5, 1] and here.now() is None, 'a position that comes too late ends the service'
here.run(True)
here.found(None, service(1, 2, -1.7e308))
assert here.now()[2] is None
here.found(None, service(0, 0, 0))
assert here.now() is None, 'stock takes 0, 0 for no position'
here.run(False)
here.found(None, GLib.Error.new_literal(Gio.io_error_quark(), 'stopped', Gio.IOErrorEnum.CANCELLED))
assert not told
here.run(True)
here.found(None, GLib.Error('Geolocation disabled'))
assert len(told) == 1 and here.asked is None
place.Geoclue = None
here.run(True)
assert len(told) == 2
print('ok')
