# SPDX-License-Identifier: GPL-3.0-or-later
"""
The colour filters and the Food mode of the stock camera, on the graphics chip: in the viewfinder, the photo and the video.

A filter is a table of 64 x 64 x 64 colours, kept as a PNG picture of 8 x 8 tiles: red goes right and green goes down in a
tile, blue counts the tiles. These files belong to the stock camera and are not part of this package.
"""
import ctypes
import functools
import mmap
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import gi
gi.require_version('Gdk', '4.0')
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import Gdk, GdkPixbuf, GLib

FOLDER = Path('/var/lib/a52q-camera/filters')
OWN = Path(GLib.get_user_data_dir()) / 'a52-filters'      # made with my_filter.py
# Names, files and order of the stock camera
STOCK = (('Warm', 'vivid_warm'), ('Cool', 'vivid_cool'), ('Lolli', 'lolli'), ('Frosty', 'pale_jaehan'), ('Blossom', 'blossom'),
         ('Ivory', 'fc03'), ('Faded', 'softtone_white_mini'), ('Soft', 'softtone_warm_mini'), ('KissMe', 'kissme'),
         ('Grayscale', 'greyscale'), ('Classic', 'classic'), ('B&W', 'c360wb'))
STRONGEST = 10

TEXTURE, BYTE, FRAMEBUFFER = 0xde1, 0x1401, 0x8d40
R8, RG8, RGBA8 = (0x8229, 0x1903), (0x822b, 0x8227), (0x8058, 0x1908)     # how a texture is kept, what its bytes are

VERTEX = b'''#version 330
out vec2 at;
void main() {
    at = vec2(gl_VertexID & 1, gl_VertexID >> 1) * 2.;
    gl_Position = vec4(at * 2. - 1., 0, 1);
}'''
# The camera delivers BT.601 with the full range.
START = b'''#version 330
uniform sampler2D luma, chroma, other;
uniform float part;
in vec2 at;
out vec4 pixel;

vec3 colour(float y, vec2 c) {
    c -= 128. / 255.;
    return clamp(vec3(y + 1.402 * c.y, y - .344136 * c.x - .714136 * c.y, y + 1.772 * c.x), 0., 1.);
}

vec3 camera(vec2 at) {
    return colour(texture(luma, at).r, texture(chroma, at).rg);
}

void give(vec3 rgb) {
    float y = dot(rgb, vec3(.299, .587, .114));
    pixel = part == 0. ? vec4(rgb, 1) : part == 1. ? vec4(y) : vec4(vec2(rgb.b - y, rgb.r - y) / vec2(1.772, 1.402) + 128. / 255., 0, 1);
}
'''
# The way through the table is the stock camera's.
FILTER = START + b'''
uniform float level;

vec3 tile(float blue, vec2 place) {
    return texture(other, vec2(mod(blue, 8.), floor(blue / 8.)) / 8. + place).rgb;
}

void main() {
    vec3 rgb = camera(at);
    float blue = clamp(rgb.b, .01, .99) * 63.;
    vec2 place = clamp((.5 + 63.5 * rgb.rg) / 512., .001, .123);
    give(mix(rgb, mix(tile(floor(blue), place), tile(ceil(blue), place), fract(blue)), level));
}'''
# Blur and edge of the circle are the stock camera's. It multiplies the white balance by the gain, on what the sensor sees.
# ponytail: we have the finished picture, so back through a usual gamma and colour matrix. White stays white, as there.
FOOD = START + b'''
uniform vec2 along, middle, radius;
uniform float again;
uniform vec3 gain;
const float far[5] = float[](0., 1.428571, 3.333333, 5.238095, 7.142857);
const float weight[5] = float[](.176197, .280313, .110893, .019406, .001268);
const mat3 colours = mat3(1.7, -.2, 0., -.55, 1.5, -.6, -.15, -.3, 1.6);

vec3 source(vec2 at) {
    return again == 0. ? camera(at) : texture(other, at).rgb;
}

void main() {
    if (along != vec2(0)) {
        vec3 sum = source(at) * weight[0];
        for (int i = 1; i < 5; i++)
            sum += (source(at + far[i] * along) + source(at - far[i] * along)) * weight[i];
        pixel = vec4(sum, 1);
        return;
    }
    vec2 away = (at - middle) / radius;
    vec3 rgb = camera(at);
    if (radius.x > 0.)
        rgb = mix(rgb, texture(other, at).rgb, smoothstep(.5, 1.8, dot(away, away)));
    vec3 light = colours * (gain * (inverse(colours) * pow(rgb, vec3(2.2))));
    float white = smoothstep(.9, 1., min(rgb.r, min(rgb.g, rgb.b)));
    give(mix(pow(clamp(light, 0., 1.), vec3(1 / 2.2)), rgb, white));
}'''
# The stock camera's rule: a pair of columns, from an odd one on, and of rows is green if one of its four places is an edge.
PEAKING = START + b'''
uniform float limit;

float light(ivec2 place) {
    return texelFetch(luma, place, 0).r * 255.;
}

bool edge(ivec2 p) {
    float a = light(p + ivec2(-1, -1)), b = light(p + ivec2(0, -1)), c = light(p + ivec2(1, -1)), d = light(p + ivec2(-1, 0)),
          e = light(p + ivec2(1, 0)), f = light(p + ivec2(-1, 1)), g = light(p + ivec2(0, 1)), h = light(p + ivec2(1, 1));
    return abs(c + e + h - a - d - f) + abs(f + g + h - a - b - c) > limit + .5;
}

void main() {
    ivec2 cell = ivec2(at * vec2(textureSize(chroma, 0))) * 2;
    bool sharp = cell.x >= 2 && cell.y >= 2 && all(lessThan(cell, textureSize(luma, 0) - ivec2(9, 2)))
        && (edge(cell) || edge(cell + ivec2(-1, 0)) || edge(cell + ivec2(0, 1)) || edge(cell + ivec2(-1, 1)));
    give(colour(texture(luma, at).r, sharp ? vec2(88. / 255.) : texture(chroma, at).rg));
}'''
# Red and blue, from cold to warm
GAINS = ((.89, 1.16), (.93, 1.11), (.965, 1.06), (.995, 1.01), (1.005, 1.005), (1.045, .91), (1.075, .86), (1.11, .81), (1.15, .76))


def file(name):
    stock = dict(STOCK).get(name)
    return FOLDER / f'{stock}.sel' if stock else OWN / f'{name}.png'


def is_own(name):
    return bool(name) and name not in dict(STOCK)


def names():
    own = sorted((path.stem for path in OWN.glob('[!.]*.png')), key=lambda name: (len(name), name))
    found = [name for name, _ in STOCK if file(name).is_file()] + own
    try:
        order = (OWN / 'order').read_text().split('\n')
    except (OSError, UnicodeError):
        return found
    return sorted(found, key=lambda name: order.index(name) if name in order else len(order))


def arrange(names):
    """The order of the list, here and in A52 Video"""
    OWN.mkdir(parents=True, exist_ok=True)
    new = OWN / '.order'
    new.write_text('\n'.join(names))
    new.replace(OWN / 'order')


class Buffer:
    """A picture in graphics memory that the window shows. It is free again when the window has let go of it."""
    files = ()

    def __del__(self, close=os.close):          # at the program's end `os` is gone first
        for file in set(self.files) - {-1}:
            close(file)


class Chip:
    """A context of the graphics chip without a window, for one thread at a time"""

    def __init__(self):
        self.egl = egl = ctypes.CDLL('libEGL.so.1')
        for name in ('eglGetPlatformDisplay', 'eglCreateContext', 'eglCreateImage', 'eglGetProcAddress'):
            getattr(egl, name).restype = ctypes.c_void_p
        self.functions, self.programs, self.tables, self.free, self.size = {}, {}, {}, [], None
        # The first device is the graphics chip. libcamera closes the usual display without a window system.
        device, count = ctypes.c_void_p(), ctypes.c_int()
        ctypes.CFUNCTYPE(ctypes.c_int)(egl.eglGetProcAddress(b'eglQueryDevicesEXT'))(1, ctypes.byref(device), ctypes.byref(count))
        self.display = ctypes.c_void_p(egl.eglGetPlatformDisplay(0x313f, device, None))
        egl.eglInitialize(self.display, None, None)
        egl.eglBindAPI(0x30a2)
        version = (ctypes.c_int * 5)(0x3098, 3, 0x30fb, 3, 0x3038)
        self.context = ctypes.c_void_p(egl.eglCreateContext(self.display, None, None, version))
        self.enter()
        self.gl('BindVertexArray', self.new('VertexArrays'))
        self.gl('BindFramebuffer', FRAMEBUFFER, self.new('Framebuffers'))
        for option in (0xcf5, 0xd05):       # rows of any length, in and out
            self.gl('PixelStorei', option, 1)

    def __del__(self):
        self.free.clear()
        self.egl.eglDestroyContext(self.display, self.context)

    def enter(self):
        self.egl.eglBindAPI(0x30a2)     # each thread has its own, leave() needs it too
        if not self.context or not self.egl.eglMakeCurrent(self.display, None, None, self.context):
            raise OSError(f'the graphics chip is not available: {self.egl.eglGetError():#x}')

    def gl(self, name, *values):
        if name not in self.functions:
            self.functions[name] = ctypes.CFUNCTYPE(ctypes.c_int)(self.egl.eglGetProcAddress(b'gl' + name.encode()))
        return self.functions[name](*values)

    def program(self, fragment):
        if fragment in self.programs:
            return self.programs[fragment]
        program = self.gl('CreateProgram')
        for kind, text in ((0x8b31, VERTEX), (0x8b30, fragment)):
            shader = self.gl('CreateShader', kind)
            self.gl('ShaderSource', shader, 1, ctypes.byref(ctypes.c_char_p(text)), None)
            self.gl('CompileShader', shader)
            self.gl('AttachShader', program, shader)
        self.gl('LinkProgram', program)
        done, problem = ctypes.c_int(), ctypes.create_string_buffer(500)
        self.gl('GetProgramiv', program, 0x8b82, ctypes.byref(done))
        if not done:
            self.gl('GetProgramInfoLog', program, 500, None, problem)
            raise OSError(problem.value.decode())
        self.gl('UseProgram', program)
        for place, name in enumerate((b'luma', b'chroma', b'other')):
            self.gl('Uniform1i', self.gl('GetUniformLocation', program, name), place)
        self.programs[fragment] = program
        return program

    def new(self, kind):
        number = ctypes.c_uint()
        self.gl('Gen' + kind, 1, ctypes.byref(number))
        return number.value

    def texture(self, width, height, kind):
        texture = self.new('Textures')
        self.gl('BindTexture', TEXTURE, texture)
        self.gl('TexStorage2D', TEXTURE, 1, kind[0], width, height)
        for option, value in ((0x2800, 0x2601), (0x2801, 0x2601), (0x2802, 0x812f), (0x2803, 0x812f)):      # linear, no repeat
            self.gl('TexParameteri', TEXTURE, option, value)
        return texture

    def fill(self, texture, width, height, kind, pixels, row=0):
        self.gl('BindTexture', TEXTURE, texture)
        self.gl('PixelStorei', 0xcf2, row)
        self.gl('TexSubImage2D', TEXTURE, 0, 0, 0, width, height, kind[1], BYTE, ctypes.c_void_p(pixels))

    def load(self, address, width, height, planes):
        """The camera's picture. planes: offset and row length of both."""
        if self.size != (width, height):
            self.drop()
            self.size = width, height
            self.inputs = self.texture(width, height, R8), self.texture(width // 2, height // 2, RG8)
        self.fill(self.inputs[0], width, height, R8, address + planes[0], planes[1])
        self.fill(self.inputs[1], width // 2, height // 2, RG8, address + planes[2], planes[3] // 2)

    def drop(self):
        if self.size:
            self.delete(*self.inputs)
            self.size = None

    def table(self, file, made):
        if (file, made) not in self.tables:
            picture = GdkPixbuf.PixbufLoader()
            picture.write(content(file, made))
            picture.close()
            picture = picture.get_pixbuf().add_alpha(False, 0, 0, 0)
            if (picture.get_width(), picture.get_height(), picture.get_rowstride()) != (512, 512, 2048):
                raise OSError(f'{file}: not a table of colours')
            self.tables[file, made] = self.texture(512, 512, RGBA8)
            pixels = ctypes.create_string_buffer(picture.get_pixels(), 512 * 2048)
            self.fill(self.tables[file, made], 512, 512, RGBA8, ctypes.addressof(pixels))
        return self.tables[file, made]

    def draw(self, texture, width, height, fragment, other, **settings):
        program = self.program(fragment)
        self.gl('UseProgram', program)
        for name, values in settings.items():
            values = values if isinstance(values, tuple) else (values,)
            self.gl(f'Uniform{len(values)}f', self.gl('GetUniformLocation', program, name.encode()), *map(ctypes.c_float, values))
        for place, source in enumerate((*self.inputs, other)):
            self.gl('ActiveTexture', 0x84c0 + place)
            self.gl('BindTexture', TEXTURE, source)
        self.gl('FramebufferTexture2D', FRAMEBUFFER, 0x8ce0, TEXTURE, texture, 0)
        self.gl('Viewport', 0, 0, width, height)
        self.gl('DrawArrays', 4, 0, 3)

    def share(self, file, width, height, code, offset, row):
        """A texture that is one plane of a dma-buf, to read and to write"""
        settings = (0x3057, width, 0x3056, height, 0x3271, code, 0x3272, file, 0x3273, offset, 0x3274, row, 0x3443, 0, 0x3444, 0, 0x3038)
        image = ctypes.c_void_p(self.egl.eglCreateImage(self.display, None, 0x3270, None, (ctypes.c_ssize_t * len(settings))(*settings)))
        if not image:
            raise OSError('the graphics chip does not take the picture')
        texture = self.new('Textures')
        self.gl('BindTexture', TEXTURE, texture)
        self.gl('EGLImageTargetTexture2DOES', TEXTURE, image)
        self.egl.eglDestroyImage(self.display, image)
        for option, value in ((0x2800, 0x2601), (0x2801, 0x2601), (0x2802, 0x812f), (0x2803, 0x812f)):
            self.gl('TexParameteri', TEXTURE, option, value)
        return texture

    def leave(self):
        self.egl.eglMakeCurrent(self.display, None, None, None)

    def delete(self, *textures):
        self.gl('DeleteTextures', len(textures), (ctypes.c_uint * len(textures))(*textures))

    def buffer(self, width, height):
        while self.free:
            buffer = self.free.pop()
            if buffer.size == (width, height):
                return buffer
            self.delete(buffer.texture)
        buffer = Buffer()
        buffer.size, buffer.texture = (width, height), self.texture(width, height, RGBA8)
        image = ctypes.c_void_p(self.egl.eglCreateImage(self.display, self.context, 0x30b1, ctypes.c_void_p(buffer.texture), None))
        query, export = (ctypes.CFUNCTYPE(ctypes.c_int)(self.egl.eglGetProcAddress(b'eglExportDMABUFImage' + name))
                         for name in (b'QueryMESA', b'MESA'))
        code, planes, layout = ctypes.c_uint(), ctypes.c_int(), (ctypes.c_uint64 * 4)()
        files, rows, offsets = (ctypes.c_int * 4)(*[-1] * 4), (ctypes.c_int * 4)(), (ctypes.c_int * 4)()
        if (not query(self.display, image, ctypes.byref(code), ctypes.byref(planes), layout)
                or not export(self.display, image, files, rows, offsets)):
            raise OSError('the graphics chip does not share its picture')
        self.egl.eglDestroyImage(self.display, image)
        buffer.files, buffer.format = files[:], (code.value, layout[0])
        # Planes of one file may come with a single descriptor.
        buffer.planes = [(file if file >= 0 else files[0], offset, row)
                         for file, offset, row in list(zip(files, offsets, rows))[:planes.value]]
        return buffer


idle = []       # to make one takes a quarter of a second


@contextmanager
def chip():
    try:
        own = idle.pop()
    except IndexError:
        own = Chip()
    own.enter()
    try:
        yield own
    finally:
        own.leave()
    idle.append(own)


class Look:
    """Changes the camera's picture. paint() draws one part of it: the colours for the window, or brightness, or colour."""

    def show(self, pixels, width, height, planes):
        """The camera's picture for the window, with the filter"""
        with chip() as own:
            own.load(ctypes.cast(pixels, ctypes.c_void_p).value, width, height, planes)
            buffer = own.buffer(width, height)
            self.paint(own, [(0, buffer.texture, width, height)], width, height)
            own.gl('Finish')
        make = Gdk.DmabufTextureBuilder()
        make.set_display(Gdk.Display.get_default())
        make.set_width(width)
        make.set_height(height)
        make.set_fourcc(buffer.format[0])
        make.set_modifier(buffer.format[1])
        make.set_n_planes(len(buffer.planes))
        for place, (file, offset, row) in enumerate(buffer.planes):
            make.set_fd(place, file)
            make.set_offset(place, offset)
            make.set_stride(place, row)
        texture = make.build(None, None)
        texture.weak_ref(own.free.append, buffer)
        return texture

    def apply_nv12(self, path, width, height):
        """Called with the finished photo before it becomes a JPEG."""
        with open(path, 'r+b') as photo, mmap.mmap(photo.fileno(), 0) as pixels, chip() as own:
            if len(pixels) == width * height * 3 // 8:      # a full size photo in little light gets its size later
                width, height = width // 2, height // 2
            if len(pixels) != width * height * 3 // 2 or width % 2 or height % 2:
                raise ValueError('wrong image size')
            start = ctypes.c_char.from_buffer(pixels)
            address = ctypes.addressof(start)
            chroma = width * height
            own.load(address, width, height, (0, width, chroma, width))
            parts = (1, R8, width, height, 0), (2, RG8, width // 2, height // 2, chroma)
            targets = [own.texture(w, h, kind) for _, kind, w, h, _ in parts]
            self.paint(own, [(part, target, w, h) for (part, _, w, h, _), target in zip(parts, targets)], width, height, photo=True)
            for (_, kind, w, h, offset), target in zip(parts, targets):
                own.gl('FramebufferTexture2D', FRAMEBUFFER, 0x8ce0, TEXTURE, target, 0)
                own.gl('ReadPixels', 0, 0, w, h, kind[1], BYTE, ctypes.c_void_p(address + offset))
            own.delete(*targets)
            problem = own.gl('GetError')
            own.drop()
            del start
        if problem:
            raise OSError(f'the graphics chip failed: {problem:#x}')


@functools.lru_cache(maxsize=16)
def content(path, _made):
    return path.read_bytes()


class Filter(Look):
    def __init__(self, name, level=STRONGEST):
        self.name, self.level = name, level
        self.file = file(name), file(name).stat().st_mtime_ns       # a new filter can get an old name
        if is_own(name):
            content(*self.file)     # it can be renamed or deleted before the photo is ready

    def paint(self, own, parts, _width, _height, photo=False):
        for part, target, w, h in parts:
            own.draw(target, w, h, FILTER, own.table(*self.file), part=part, level=self.level / STRONGEST)


class Samples:
    """
    Small pictures of what the camera sees, one with each filter, for the list. look() gets every picture of the viewfinder.
    found(pictures) is called from another thread while names are 'wanted': RGBA of SIZE by name, None is the one without a filter.
    """
    SIZE = 96, 72
    EVERY = .3
    wanted, level, busy, last = (), STRONGEST, False, 0

    def __init__(self, found):
        self.found = found

    def look(self, *picture):
        if self.wanted and not self.busy and time.monotonic() - self.last >= self.EVERY:
            self.busy, self.last = True, time.monotonic()
            threading.Thread(target=self.read, args=(tuple(self.wanted), self.level, *picture), daemon=True).start()

    def read(self, *picture):
        try:
            self.found(self.make(*picture))
        finally:
            self.busy = False

    def make(self, names, level, pixels, width, height, planes):
        plain = Filter(next(filter(None, names)), 0)
        with chip() as own:
            own.load(ctypes.cast(pixels, ctypes.c_void_p).value, width, height, planes)
            # In two steps: each takes only four of the pixels below one of its own.
            sizes = (width // 4, height // 4), (width // 8, height // 8)
            between = [own.texture(*size, kind) for size, kind in zip(sizes, (R8, RG8))]
            last = own.texture(*self.SIZE, RGBA8)
            whole, made = own.inputs, {}
            try:
                plain.paint(own, [(part, target, *size) for part, target, size in zip((1, 2), between, sizes)], width, height)
                own.inputs = between
                for name in names:
                    (Filter(name, level) if name else plain).paint(own, [(0, last, *self.SIZE)], width, height)
                    made[name] = ctypes.create_string_buffer(self.SIZE[0] * self.SIZE[1] * 4)
                    own.gl('ReadPixels', 0, 0, *self.SIZE, RGBA8[1], BYTE, made[name])
            finally:
                own.inputs = whole
                own.delete(*between, last)
        return {name: picture.raw for name, picture in made.items()}


class Food(Look):
    """Sharp in a circle and softer around it, warmer or colder"""
    SIZES = .2, .4, 1       # of the circle against the long side of the picture: least, at first, most

    def __init__(self, middle=(.5, .5), size=SIZES[1], warmth=4, blur=True):
        self.middle, self.size, self.warmth, self.blur = middle, size, warmth, blur

    def paint(self, own, parts, width, height, photo=False):
        red, blue = GAINS[self.warmth]
        final = dict(along=(0, 0), middle=self.middle, gain=(red, 1, blue),
                     radius=(self.size / 2, self.size / 2 * width / height) if self.blur else (0, 0))
        halves = [own.texture(width // 2, height // 2, RGBA8) for _ in range(2)] if self.blur else [0]
        if self.blur:
            # A larger photo gets a wider blur, several times.
            large = min(width * height / 1920 / 1080 / 2, 10) if photo else 0
            step = 1 + large / 4
            for turn in range(1 + int(large)):
                own.draw(halves[1], width // 2, height // 2, FOOD, halves[0], along=(step / width, 0), again=turn)
                own.draw(halves[0], width // 2, height // 2, FOOD, halves[1], along=(0, step / height), again=1)
        for part, target, w, h in parts:
            own.draw(target, w, h, FOOD, halves[0], part=part, **final)
        if self.blur:
            own.delete(*halves)


class Peaking(Look):
    """Marks the sharp edges, for the focus by hand. tone: Pro's tables for brightness and colour, which come first."""

    def __init__(self, zoom=1, tone=None):
        self.limit, self.tone = int(200 - 10 * (zoom - 1)), tone

    def show(self, pixels, width, height, planes):
        if self.tone:
            pixels = pixels[:planes[2]].translate(self.tone[0]) + pixels[planes[2]:].translate(self.tone[1])
        return super().show(pixels, width, height, planes)

    def paint(self, own, parts, _width, _height, photo=False):
        for part, target, w, h in parts:
            own.draw(target, w, h, PEAKING, 0, part=part, limit=self.limit)


class Film:
    """
    Changes the pictures of a running camera in its own buffers, for the recorder and the window alike. 'look' may be
    set at any time. The rows of the camera's pictures need a multiple of 64 bytes, all video sizes have that.
    """
    look = chip = targets = None

    def open(self):
        """Before the camera starts, this takes longer than a picture."""
        self.buffers = {}
        if not self.chip:
            self.chip = Chip()
            self.chip.program(FILTER)
            self.chip.leave()

    def __call__(self, file, width, height, luma, luma_row, chroma, chroma_row):
        look, own = self.look, self.chip
        if not look:
            return
        own.enter()
        try:
            key = file, width, height, luma, chroma
            if key not in self.buffers:
                self.buffers[key] = (own.share(file, width, height, 0x20203852, luma, luma_row),                  # R8
                                     own.share(file, width // 2, height // 2, 0x38385247, chroma, chroma_row))    # GR88
            sizes = (width, height), (width // 2, height // 2)
            if not self.targets:
                self.targets = [own.texture(*size, kind) for size, kind in zip(sizes, (R8, RG8))]
            own.inputs = self.buffers[key]
            look.paint(own, [(part, target, *size) for part, target, size in zip((1, 2), self.targets, sizes)], width, height)
            for source, target, size in zip(self.targets, own.inputs, sizes):
                own.gl('CopyImageSubData', source, TEXTURE, 0, 0, 0, 0, target, TEXTURE, 0, 0, 0, 0, *size, 1)
            own.gl('Finish')
        finally:
            own.leave()

    def clear(self):
        """After the camera has stopped"""
        self.chip.enter()
        self.chip.delete(*(self.targets or ()), *(texture for pair in self.buffers.values() for texture in pair))
        self.buffers, self.targets = {}, None
        self.chip.leave()
