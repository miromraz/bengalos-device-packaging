# SPDX-License-Identifier: GPL-3.0-or-later
"""A filter with the colours of a picture, like "My Filters" of the stock camera. Its own library does it in a closed box."""
from pathlib import Path
import re
import subprocess

import gi
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import GdkPixbuf, GLib

import beauty
import filters

ROOT = Path.home() / '.local/lib/a52-my-filter/root'
SIDE, TABLE = 256, 512
SMALLEST, LONGEST = 300, 2.66       # the stock app refuses other pictures


def make(picture):
    """The name of the new filter. ValueError says what is wrong with the picture."""
    form, width, height = GdkPixbuf.Pixbuf.get_file_info(str(picture))
    if not form:
        raise ValueError('Not a picture')
    if min(width, height) < SMALLEST:
        raise ValueError('Picture too small for a filter')
    if max(width, height) / min(width, height) >= LONGEST:
        raise ValueError('Picture too long for a filter')
    # ponytail: the whole picture counts. The stock app first cuts out what looks important and lets you change that
    small = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(picture), SIDE, SIDE, False)
    flat = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, SIDE, SIDE)
    flat.fill(0xffffffff)
    small.composite(flat, 0, 0, SIDE, SIDE, 0, 0, 1, 1, GdkPixbuf.InterpType.NEAREST, 255)
    table = subprocess.run(beauty.sandbox(ROOT, '/h/myfilter', '/h/MyFilterModel.tflite'), input=flat.get_pixels(),
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=60).stdout
    if len(table) != TABLE * TABLE * 3:
        raise OSError('no table of colours')
    numbers = [int(name[7:]) for name in filters.names() if re.fullmatch(r'Filter \d+', name)]
    name = f'Filter {max(numbers, default=0) + 1}'
    filters.OWN.mkdir(parents=True, exist_ok=True)
    part = filters.OWN / '.new'
    GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes(table), GdkPixbuf.Colorspace.RGB, False, 8, TABLE, TABLE, TABLE * 3).savev(str(part), 'png')
    part.rename(filters.file(name))
    return name
