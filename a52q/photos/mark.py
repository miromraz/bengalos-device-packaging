# SPDX-License-Identifier: GPL-3.0-or-later
"""The watermark: the name of the phone, the date and the time in a corner of the photo. Size and place as Samsung's camera app has them."""
import mmap
import os

import cairo

NAME, LONGEST = 'Galaxy A52', 28
# Stock takes the phone's own font, too, or Noto Serif. It also has Roboto and one of Samsung's.
FONTS = ('Adwaita Sans', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD), ('Noto Serif', cairo.FONT_SLANT_ITALIC, cairo.FONT_WEIGHT_NORMAL)
TEXT, LINE, EDGE, STROKE = 10.5, 15, 20, .5     # in parts of 1/360 of the short side
LOWER = 12      # more edge above in an upright photo of the shape Full
WHITE, SHADE = 252 / 255, .25
# Stock's choices: month in full, short, or only numbers, and the two clocks
DATES, TIMES = ('%-d %B %Y', '%-d %b %Y', '%Y.%m.%d'), ('%H:%M', '%-I:%M %p')


def words(name, moment, when):
    """The lines. moment: how the date and the time are written, if at all"""
    return [*([name] if name else []), *([when.strftime(moment)] if moment else [])]


def paint(data, start, stride, box, rows, place, lines, unit, side, font, colour):
    """Blends the lines into the bytes of the picture. box: left, top, right, bottom. rows: 1 for brightness, 2 for colour with half the rows"""
    left, top, right, bottom = box
    wide, high = right - left, (bottom - top) // rows
    shown = cairo.ImageSurface(cairo.FORMAT_A8, wide, high)
    step, copy = shown.get_stride(), shown.get_data()
    for y in range(high):
        at = start + (top // rows + y) * stride + left
        copy[y * step:y * step + wide] = data[at:at + wide]
    shown.mark_dirty()
    draw = cairo.Context(shown)
    draw.scale(1, 1 / rows)
    draw.translate(-left, -top)
    draw.transform(place)
    draw.select_font_face(*font)
    draw.set_font_size(TEXT * unit)
    draw.set_line_width(STROKE * unit)
    widest = max(draw.text_extents(line).x_advance for line in lines)
    for number, line in enumerate(lines):
        draw.move_to((widest - draw.text_extents(line).x_advance) * side, draw.font_extents()[0] + number * LINE * unit)
        draw.text_path(line)
    for act, level, strength in (draw.stroke_preserve, colour[0], SHADE), (draw.fill, colour[1], 1):
        path = draw.copy_path()
        draw.set_operator(cairo.OPERATOR_DEST_OUT)
        draw.set_source_rgba(0, 0, 0, strength)
        act()
        if level:
            draw.new_path()
            draw.append_path(path)
            draw.set_operator(cairo.OPERATOR_ADD)
            draw.set_source_rgba(0, 0, 0, level)
            act()
    shown.flush()
    for y in range(high):
        at = start + (top // rows + y) * stride + left
        data[at:at + wide] = copy[y * step:y * step + wide]


def sample(lines, side, high, serif):
    """How it will look: width, height and brightness of the part of an upright grey photo where the mark is"""
    w, h, seen = 720, 960, 210
    with open(os.memfd_create('mark'), 'w+b') as file:
        file.write(bytes([100]) * (w * h * 3 // 2))
        file.flush()
        apply(f'/proc/self/fd/{file.fileno()}', w, h, 1, lines, side, high, serif)
        file.seek(0 if high else (h - seen) * w)
        return w, seen, file.read(w * seen)


def apply(path, w, h, orientation, lines, side=0, high=False, serif=False, zoom=1, to=None):
    """Draws on the NV12 picture in this file, inside the part of it that the photo will have. side: 0 left, .5 middle, 1 right. high: above"""
    if os.path.getsize(path) == w * h * 3 // 8:
        w, h = w // 2, h // 2
    scale = min(w / to[0], h / to[1]) / zoom if to else 1
    across, down = (scale * to[0], scale * to[1]) if to else (w, h)
    unit = min(across, down) / 360
    # From the upright photo to the picture, which lies on its side
    turned = orientation in (6, 8)
    width = down if turned else across
    height = across if turned else down
    x, y = (w - across) / 2, (h - down) / 2
    place = {1: cairo.Matrix(1, 0, 0, 1, x, y), 3: cairo.Matrix(-1, 0, 0, -1, x + across, y + down),
             6: cairo.Matrix(0, -1, 1, 0, x, y + down), 8: cairo.Matrix(0, 1, -1, 0, x + across, y)}[orientation]
    ruler = cairo.Context(cairo.ImageSurface(cairo.FORMAT_A8, 1, 1))
    ruler.select_font_face(*FONTS[serif])
    ruler.set_font_size(TEXT * unit)
    space, long = ruler.text_extents(' ').x_advance, max(ruler.text_extents(line).x_advance for line in lines)
    edge = EDGE * unit + space
    above = EDGE + LOWER * (height > 2 * width)
    place.translate(edge + (width - 2 * edge - long) * side, above * unit if high else height - (EDGE + len(lines) * LINE) * unit)
    corners = [place.transform_point(a, b) for a in (-unit, long + unit) for b in (0, len(lines) * LINE * unit)]
    box = [round(pick(c[i] for c in corners) / 2) * 2 for pick in (min, max) for i in (0, 1)]
    box = [max(0, box[0]), max(0, box[1]), min(w, box[2]), min(h, box[3])]
    with open(path, 'r+b') as picture, mmap.mmap(picture.fileno(), 0) as data:
        paint(data, 0, w, box, 1, place, lines, unit, side, FONTS[serif], (0, WHITE))
        paint(data, w * h, w, box, 2, place, lines, unit, side, FONTS[serif], (SHADE * 128 / 255, 128 / 255))
