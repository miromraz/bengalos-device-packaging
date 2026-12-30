# SPDX-License-Identifier: GPL-3.0-or-later
"""
The colour filters of the stock camera, on the graphics chip: in the viewfinder and in the photo.

A filter is a table of 64 x 64 x 64 colours, kept as a PNG picture of 8 x 8 tiles: red goes right and green goes down in a
tile, blue counts the tiles. These files belong to the stock camera and are not part of this package.
"""
import ctypes
import mmap
import os
from contextlib import contextmanager
from pathlib import Path

import gi
gi.require_version('Gdk', '4.0')
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import Gdk, GdkPixbuf

FOLDER = Path('/var/lib/a52q-camera/filters')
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
# The camera delivers BT.601 with the full range. The way through the table is the stock camera's.
FRAGMENT = b'''#version 330
uniform sampler2D luma, chroma, table;
uniform float level;
uniform int part;
in vec2 at;
out vec4 pixel;

vec3 tile(float blue, vec2 place) {
    return texture(table, vec2(mod(blue, 8.), floor(blue / 8.)) / 8. + place).rgb;
}

void main() {
    float y = texture(luma, at).r;
    vec2 c = texture(chroma, at).rg - 128. / 255.;
    vec3 rgb = clamp(vec3(y + 1.402 * c.y, y - .344136 * c.x - .714136 * c.y, y + 1.772 * c.x), 0., 1.);
    float blue = clamp(rgb.b, .01, .99) * 63.;
    vec2 place = clamp((.5 + 63.5 * rgb.rg) / 512., .001, .123);
    rgb = mix(rgb, mix(tile(floor(blue), place), tile(ceil(blue), place), fract(blue)), level);
    y = dot(rgb, vec3(.299, .587, .114));
    pixel = part == 0 ? vec4(rgb, 1) : part == 1 ? vec4(y) : vec4(vec2(rgb.b - y, rgb.r - y) / vec2(1.772, 1.402) + 128. / 255., 0, 1);
}'''


def names():
    return [name for name, file in STOCK if (FOLDER / f'{file}.sel').is_file()]


class Buffer:
    """A picture in graphics memory that the window shows. It is free again when the window has let go of it."""
    files = ()

    def __del__(self):
        for file in set(self.files) - {-1}:
            os.close(file)


class Chip:
    """A context of the graphics chip without a window, for one thread at a time"""

    def __init__(self):
        self.egl = egl = ctypes.CDLL('libEGL.so.1')
        for name in ('eglGetPlatformDisplay', 'eglCreateContext', 'eglCreateImage', 'eglGetProcAddress'):
            getattr(egl, name).restype = ctypes.c_void_p
        self.functions, self.tables, self.free, self.size = {}, {}, [], None
        self.display = ctypes.c_void_p(egl.eglGetPlatformDisplay(0x31dd, None, None))       # no window system
        egl.eglInitialize(self.display, None, None)
        egl.eglBindAPI(0x30a2)
        version = (ctypes.c_int * 5)(0x3098, 3, 0x30fb, 3, 0x3038)
        self.context = ctypes.c_void_p(egl.eglCreateContext(self.display, None, None, version))
        self.enter()
        self.program = self.gl('CreateProgram')
        for kind, text in ((0x8b31, VERTEX), (0x8b30, FRAGMENT)):
            shader = self.gl('CreateShader', kind)
            self.gl('ShaderSource', shader, 1, ctypes.byref(ctypes.c_char_p(text)), None)
            self.gl('CompileShader', shader)
            self.gl('AttachShader', self.program, shader)
        self.gl('LinkProgram', self.program)
        done, problem = ctypes.c_int(), ctypes.create_string_buffer(500)
        self.gl('GetProgramiv', self.program, 0x8b82, ctypes.byref(done))
        if not done:
            self.gl('GetProgramInfoLog', self.program, 500, None, problem)
            raise OSError(problem.value.decode())
        self.gl('UseProgram', self.program)
        self.gl('BindVertexArray', self.new('VertexArrays'))
        self.gl('BindFramebuffer', FRAMEBUFFER, self.new('Framebuffers'))
        for option in (0xcf5, 0xd05):       # rows of any length, in and out
            self.gl('PixelStorei', option, 1)
        for place, name in enumerate((b'luma', b'chroma', b'table')):
            self.gl('Uniform1i', self.uniform(name), place)
        self.part, self.level = self.uniform(b'part'), self.uniform(b'level')

    def __del__(self):
        self.free.clear()
        self.egl.eglDestroyContext(self.display, self.context)

    def enter(self):
        if not self.context or not self.egl.eglMakeCurrent(self.display, None, None, self.context):
            raise OSError('the graphics chip is not available')

    def gl(self, name, *values):
        if name not in self.functions:
            self.functions[name] = ctypes.CFUNCTYPE(ctypes.c_int)(self.egl.eglGetProcAddress(b'gl' + name.encode()))
        return self.functions[name](*values)

    def uniform(self, name):
        return self.gl('GetUniformLocation', self.program, name)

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
            self.gl('DeleteTextures', 2, (ctypes.c_uint * 2)(*self.inputs))
            self.size = None

    def draw(self, part, texture, width, height, name, level):
        if name not in self.tables:
            picture = GdkPixbuf.PixbufLoader()
            picture.write((FOLDER / f'{dict(STOCK)[name]}.sel').read_bytes())
            picture.close()
            picture = picture.get_pixbuf().add_alpha(False, 0, 0, 0)
            if (picture.get_width(), picture.get_height(), picture.get_rowstride()) != (512, 512, 2048):
                raise OSError(f'{name}: not a table of colours')
            self.tables[name] = self.texture(512, 512, RGBA8)
            pixels = ctypes.create_string_buffer(picture.get_pixels(), 512 * 2048)
            self.fill(self.tables[name], 512, 512, RGBA8, ctypes.addressof(pixels))
        for place, source in enumerate((*self.inputs, self.tables[name])):
            self.gl('ActiveTexture', 0x84c0 + place)
            self.gl('BindTexture', TEXTURE, source)
        self.gl('FramebufferTexture2D', FRAMEBUFFER, 0x8ce0, TEXTURE, texture, 0)
        self.gl('Uniform1i', self.part, part)
        self.gl('Uniform1f', self.level, ctypes.c_float(level / STRONGEST))
        self.gl('Viewport', 0, 0, width, height)
        self.gl('DrawArrays', 4, 0, 3)

    def buffer(self, width, height):
        while self.free:
            buffer = self.free.pop()
            if buffer.size == (width, height):
                return buffer
            self.gl('DeleteTextures', 1, ctypes.byref(ctypes.c_uint(buffer.texture)))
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
        own.egl.eglMakeCurrent(own.display, None, None, None)
    idle.append(own)


class Filter:
    def __init__(self, name, level=STRONGEST):
        self.name, self.level = name, level

    def show(self, pixels, width, height, planes):
        """The camera's picture for the window, with the filter"""
        with chip() as own:
            own.load(ctypes.cast(pixels, ctypes.c_void_p).value, width, height, planes)
            buffer = own.buffer(width, height)
            own.draw(0, buffer.texture, width, height, self.name, self.level)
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
            for part, kind, w, h, offset in ((1, R8, width, height, 0), (2, RG8, width // 2, height // 2, chroma)):
                target = own.texture(w, h, kind)
                own.draw(part, target, w, h, self.name, self.level)
                own.gl('ReadPixels', 0, 0, w, h, kind[1], BYTE, ctypes.c_void_p(address + offset))
                own.gl('DeleteTextures', 1, ctypes.byref(ctypes.c_uint(target)))
            problem = own.gl('GetError')
            own.drop()
            del start
        if problem:
            raise OSError(f'the graphics chip failed: {problem:#x}')
