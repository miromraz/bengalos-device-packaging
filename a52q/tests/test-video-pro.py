"""test-video-pro.py APP OUT: Pro in A52 Video on the phone, each setting while a recording runs. OUT gets the clip."""
from pathlib import Path
import ctypes as c
import re
import subprocess
import sys
import time

app_dir, out = map(Path, sys.argv[1:3])
sys.path.insert(0, str(app_dir))
import a52_video
from a52_video import GLib, Gtk, SPEEDS, PRO, Video, filters, pro

began, steps, times, marked = time.monotonic(), [], [], []


def mark(self, *picture, real=filters.Peaking.paint):
    marked.append(time.monotonic())
    real(self, *picture)


filters.Peaking.paint = mark


def read(name):
    """What the camera reports for its pictures"""
    view = app.direct.view
    kind = view.gobject.g_object_class_find_property
    kind.restype, kind.argtypes = c.POINTER(c.c_void_p * 4), [c.c_void_p, c.c_char_p]
    # GParamSpec: class, name, flags and padding, value_type
    spec = kind(c.cast(view.camera, c.POINTER(c.c_void_p))[0], name.encode())
    value = (c.c_uint64 * 3)()
    view.gobject.g_value_init(value, spec.contents[3])
    view.gobject.g_object_get_property(view.camera, name.encode(), value)
    text = view.text(value)
    found = c.string_at(text).decode()
    view.glib.g_free(text)
    return [float(n) for n in re.findall(r'-?\d+\.?\d*', re.sub(r'\(\w+\)', '', found))] or [found]


def light(clip):
    """Brightness of the clip twice per second"""
    text = subprocess.run(['ffmpeg', '-v', 'error', '-i', clip, '-vf',
                           'fps=2,scale=480:-2,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-',
                           '-f', 'null', '-'], capture_output=True, text=True, check=True).stdout
    return [round(float(v)) for v in re.findall(r'YAVG=([\d.]+)', text)]


def report(name):
    values = {k: read(k) for k in ('exposure-time', 'analogue-gain', 'digital-gain', 'colour-gains', 'lens-position')}
    values['gain'] = values['analogue-gain'][0] * values['digital-gain'][0]
    print(f'{name}: at {time.monotonic() - app.first:.1f} s', ' '.join(f'{k} {v}' for k, v in values.items()), flush=True)
    return values


def expect(speed, iso, values):
    assert abs(values['exposure-time'][0] - 1e6 / speed) < 30, values
    assert abs(values['gain'] / (PRO[0] * iso / 100) - 1) < .02, values


def drive():
    now = time.monotonic()
    try:
        assert now - began < 80, ('too long', steps, app.mode, app.status.get_text())
        if not app.window:
            return True
        if not steps:
            app.pro.set_active(True)
            assert app.panel.get_visible() and app.bias.get_visible()
            steps.append('idle')
        elif steps[-1] == 'idle' and now - began > 3:
            # The window without a camera picture
            w, h = app.window.get_width(), app.window.get_height()
            snap = Gtk.Snapshot()
            Gtk.WidgetPaintable.new(app.window).snapshot(snap, w, h)
            app.window.get_renderer().render_texture(snap.to_node(), None).save_to_png(str(out / 'window.png'))
            app.button.emit('clicked')
            steps.append('open')
        elif steps == ['idle']:
            return True
        elif app.first is None or app.mode not in ('preview', 'recording') and steps[-1] != 'stop':
            return True
        elif steps[-1] == 'open' and now - app.first > 3:
            times.append(report('auto')['lens-position'])
            app.speed.set_selected(1 + SPEEDS.index('1/60'))
            app.iso.set_selected(1 + pro.ISO.index(400))
            assert not app.bias.get_visible()
            steps.append('manual')
            times.append(now)
        elif steps[-1] == 'manual' and now - times[-1] > 2:
            expect(60, 400, report('1/60 s ISO 400'))
            assert app.window.measure(Gtk.Orientation.HORIZONTAL, -1).minimum <= 360
            app.distance.set_value(3)
            app.peak(True)                  # a finger on the focus slider
            steps.append('green')
            times.append(now)
        elif steps[-1] == 'green' and now - times[-1] > 2:
            print(f'green edges in {len(marked)} pictures in 2 s')
            assert len(marked) >= 50
            app.button.emit('clicked')      # the recording starts with these settings
            steps.append('record')
        elif steps[-1] == 'record' and app.mode == 'recording' and now - app.first > 2:
            assert app.film.look is None and marked[-1] < app.first
            expect(60, 400, report('recording'))
            app.speed.set_selected(1 + SPEEDS.index('1/250'))
            app.iso.set_selected(1 + pro.ISO.index(3200))
            steps.append('faster')
            times.append(now)
        elif steps[-1] == 'faster' and now - times[-1] > 2:
            expect(250, 3200, report('1/250 s ISO 3200'))
            app.iso.set_selected(0)
            steps.append('gain to the metering')
            times.append(now)
        elif steps[-1] == 'gain to the metering' and now - times[-1] > 2:
            values = report('1/250 s ISO Auto')
            assert abs(values['exposure-time'][0] - 4000) < 30 and values['gain'] > PRO[0] * 4.4, values
            app.speed.set_selected(0)
            app.iso.set_selected(1 + pro.ISO.index(800))
            steps.append('time to the metering')
            times.append(now)
        elif steps[-1] == 'time to the metering' and now - times[-1] > 2:
            values = report('Auto ISO 800')
            assert -.05 < values['gain'] / PRO[0] / 8 - 1 < .15 and values['exposure-time'][0] > 4100, values
            app.speed.set_selected(1)
            app.iso.set_selected(1 + pro.ISO.index(100))
            app.distance.set_value(9)
            assert not app.auto_focus.get_active()
            steps.append('near')
            times.append(now)
        elif steps[-1] == 'near' and now - times[-1] > 2:
            values = report('1/30 s ISO 100, near')
            expect(30, 100, values)
            assert abs(values['lens-position'][0] - 9) < .3
            app.distance.set_value(1)
            app.balance.set_selected(1)
            steps.append('warm light')
            times.append(now)
        elif steps[-1] == 'warm light' and now - times[-1] > 2:
            values = report('far, first white balance')
            assert abs(values['lens-position'][0] - 1) < .3
            assert all(abs(a - b) < .01 for a, b in zip(values['colour-gains'], app.presets[1][1:]))
            app.reset_pro()
            assert app.auto_focus.get_active() and app.bias.get_visible()
            steps.append('reset')
            times.append(now)
        elif steps[-1] == 'reset' and now - times[-1] > 3:
            values = report('reset')
            app.bias.set_selected(0)
            steps.append('dark')
            times.append(now)
        elif steps[-1] == 'dark' and now - times[-1] > 3:
            report('-2 EV')
            app.button.emit('clicked')
            steps.append('stop')
        elif steps[-1] == 'stop' and app.mode == 'idle':
            print(app.status.get_text().replace('\n', ' '))
            assert app.last_clip and app.last_clip.exists()
            print('brightness', *light(app.last_clip))
            print('PASS')
            app.window.close()
            return False
    except Exception as exc:
        print('FAIL', steps, type(exc).__name__, exc, flush=True)
        app.closing = True
        app.halt() if app.mode in ('preview', 'recording') else app.quit()
        return False
    return True


Video.video_folder = lambda self: out
app = Video()
GLib.timeout_add(100, drive)
app.run([])
