# SPDX-License-Identifier: GPL-3.0-or-later
"""Hand the camera's own NV12 buffers to the window and take zoom and focus from it. ctypes only, no GI.

A52 Video runs its pipeline in the window's process and uses Direct. A52 Photo has a camera process, serve().
The channel is a seqpacket socket. To the window: HEAD with a dmabuf, once per picture. From it: b'\\0' and the
number of a picture it is done with, 'zoom 2.5', 'focus .4 .6' (in the shown part of the sensor's picture, two more numbers:
the place for the exposure) or 'focus'.
'set exposure-time 20000' changes any other setting of the camera element.
A pipeline that ends in RGB, for the modes that change the preview, goes to a pipe instead.
"""
import ctypes as c
import os
import queue
import re
import select
import socket
import struct
import time

HEAD = struct.Struct('=7IQ')    # number, width, height, offset and stride of Y, offset and stride of CbCr, moment
moment = None                   # when the camera began with the newest picture, in ns of CLOCK_MONOTONIC
LENT = 3                        # The camera has eight buffers and needs some of them.


class Error(c.Structure):
    _fields_ = [('domain', c.c_uint), ('code', c.c_int), ('message', c.c_char_p)]


class Meta(c.Structure):
    """GstVideoMeta"""
    _fields_ = [('flags', c.c_int), ('info', c.c_void_p), ('buffer', c.c_void_p), ('frame_flags', c.c_int),
                ('format', c.c_int), ('id', c.c_int), ('width', c.c_uint), ('height', c.c_uint),
                ('planes', c.c_uint), ('offset', c.c_size_t * 4), ('stride', c.c_int * 4)]


class Buffer(c.Structure):
    """The beginning of GstBuffer"""
    _fields_ = [('object', c.c_uint64 * 8), ('pool', c.c_void_p), ('pts', c.c_uint64)]


class Probe(c.Structure):
    """GstPadProbeInfo"""
    _fields_ = [('type', c.c_int), ('id', c.c_ulong), ('data', c.c_void_p)]


PROBE = c.CFUNCTYPE(c.c_int, c.c_void_p, c.POINTER(Probe), c.c_void_p)


def window(whole, zoom=1, spot=None):
    """The centred part of the picture that a zoom shows, or the focus field around a point of it."""
    x, y, w, h = whole
    x, y, w, h = x + w * (1 - 1 / zoom) / 2, y + h * (1 - 1 / zoom) / 2, w / zoom, h / zoom
    if spot:
        # Samsung's field for a touch: an eighth of the picture
        u, v = (min(max(p, 1 / 16), 15 / 16) for p in spot)
        x, y, w, h = x + w * (u - 1 / 16), y + h * (v - 1 / 16), w / 8, h / 8
    return tuple(int(v) // 2 * 2 for v in (x, y, w, h))


class View:
    """Camera element and app sink 'view' of a pipeline: its pictures, zoom and focus."""

    def __init__(self, pipe, name='camera', whole=None):
        ptr = c.c_void_p
        libs = {lib: c.CDLL(f'lib{lib}-1.0.so.0') for lib in ('gstreamer', 'gstapp', 'gstallocators', 'gstvideo')}
        self.glib, self.gobject = c.CDLL('libglib-2.0.so.0'), c.CDLL('libgobject-2.0.so.0')

        def bind(name, result, *args, lib='gstreamer'):
            f = getattr(libs[lib], 'gst_' + name)
            f.restype, f.argtypes = result, args
            return f

        self.pull = bind('app_sink_try_pull_sample', ptr, ptr, c.c_uint64, lib='gstapp')
        self.unref = bind('sample_unref', None, ptr)
        self.buffer = bind('sample_get_buffer', ptr, ptr)
        self.memory = bind('buffer_peek_memory', ptr, ptr, c.c_uint)
        self.length = bind('buffer_get_size', c.c_size_t, ptr)
        self.extract = bind('buffer_extract', c.c_size_t, ptr, c.c_size_t, ptr, c.c_size_t)
        self.find = bind('buffer_find_memory', c.c_int, ptr, c.c_size_t, c.c_size_t, c.POINTER(c.c_uint),
                         c.POINTER(c.c_uint), c.POINTER(c.c_size_t))
        self.sizes = bind('memory_get_sizes', c.c_size_t, ptr, c.POINTER(c.c_size_t), ptr)
        self.is_dmabuf = bind('is_dmabuf_memory', c.c_int, ptr, lib='gstallocators')
        self.fd = bind('fd_memory_get_fd', c.c_int, ptr, lib='gstallocators')
        self.meta = bind('buffer_get_video_meta', c.POINTER(Meta), ptr, lib='gstvideo')
        self.assign = bind('util_set_object_arg', None, ptr, c.c_char_p, c.c_char_p)
        self.text = bind('value_serialize', ptr, ptr)
        self.array_type = bind('value_array_get_type', c.c_size_t)
        self.release = bind('object_unref', None, ptr)
        self.pad = bind('element_get_static_pad', ptr, ptr, c.c_char_p)
        self.probe = bind('pad_add_probe', c.c_ulong, ptr, c.c_int, PROBE, ptr, ptr)
        self.gobject.g_value_init.argtypes = [ptr, c.c_size_t]
        self.gobject.g_object_get_property.argtypes = [ptr, c.c_char_p, ptr]
        self.glib.g_free.argtypes = [ptr]
        self.base, self.pipe = bind('element_get_base_time', c.c_uint64, ptr), pipe
        named = bind('bin_get_by_name', ptr, ptr, c.c_char_p)
        self.camera, self.sink = named(pipe, name.encode()), named(pipe, b'view')
        # The part of the sensor in use without a zoom. The camera tells it with the first picture.
        self.whole, self.zoom = whole, 1

    def change(self, work):
        """work(dmabuf and layout) gets each picture before anyone else has it."""
        def each(_pad, info, _):
            try:
                work(*self.places(info.contents.data))
            except (OSError, RuntimeError) as problem:
                work.look = None
                print('No filter:', problem)
            return 1        # GST_PAD_PROBE_OK
        self.each = PROBE(each)
        pad = self.pad(self.camera, b'src')
        self.probe(pad, 16, self.each, None, None)      # buffers
        self.release(pad)

    def close(self):
        for thing in (self.camera, self.sink):
            if thing:
                self.release(thing)
        self.camera = self.sink = None

    def picture(self, timeout):
        """A sample, or None after 'timeout' seconds."""
        sample = self.pull(self.sink, int(timeout * 1e9))
        if sample and not self.whole and self.camera:
            value = (c.c_uint64 * 3)()
            self.gobject.g_value_init(value, self.array_type())
            self.gobject.g_object_get_property(self.camera, b'scaler-crop', value)
            found = self.text(value)
            try:
                numbers = re.findall(r'\d+', re.sub(r'\(\w+\)', '', c.string_at(found).decode()))
            finally:
                self.glib.g_free(found)
            if len(numbers) == 4:
                self.whole = tuple(map(int, numbers))
        return sample

    def command(self, text):
        name, *numbers = text.split()
        if name == 'set':
            self.assign(self.camera, *(word.encode() for word in numbers))
            return
        numbers = [float(n) for n in numbers]
        if not self.whole:
            return
        if name == 'zoom':
            self.zoom = min(max(numbers[0], 1), 10)
            self.assign(self.camera, b'scaler-crop', ('<%d,%d,%d,%d>' % window(self.whole, self.zoom)).encode())
        else:
            if numbers:
                places = ['<%d,%d,%d,%d>' % window(self.whole, self.zoom, spot) for spot in zip(numbers[::2], numbers[1::2])]
                self.assign(self.camera, b'af-windows', f'<{",".join(places)}>'.encode())
            self.assign(self.camera, b'af-metering', b'windows' if numbers else b'auto')

    def pixels(self, sample):
        """The bytes of a picture that no longer lies in a camera buffer, else None."""
        buffer = self.buffer(sample)
        if self.is_dmabuf(self.memory(buffer, 0)):
            return None
        pixels = c.create_string_buffer(self.length(buffer))
        self.extract(buffer, 0, pixels, len(pixels))
        return pixels.raw

    def layout(self, sample):
        """Its dmabuf, then width, height, offset and stride of Y, offset and stride of CbCr"""
        global moment
        buffer, now = self.buffer(sample), time.monotonic_ns()
        # Some cameras count from the start of the pipeline, others give the clock itself.
        own = Buffer.from_address(buffer).pts
        moment = next((t for t in (own + self.base(self.pipe), own) if now - 10**9 < t <= now), now)
        return self.places(buffer)

    def places(self, buffer):
        meta, places, part = self.meta(buffer), [], None
        for plane in (0, 1):
            index, length, skip, start = c.c_uint(), c.c_uint(), c.c_size_t(), c.c_size_t()
            if (not meta or not self.find(buffer, meta.contents.offset[plane], 1, index, length, skip)
                    or part not in (None, self.memory(buffer, index))):
                raise RuntimeError('unexpected picture layout')
            part = self.memory(buffer, index)
            self.sizes(part, start, None)
            places += [start.value + skip.value, meta.contents.stride[plane]]
        return self.fd(part), meta.contents.width, meta.contents.height, *places


class Picture:
    """A camera buffer on loan. Its memory stays valid, its content until the camera comes round to it again."""

    def __init__(self, fd, *places):
        self.fd, self.places = os.dup(fd), places

    def __del__(self):
        os.close(self.fd)


class Direct:
    """For gst_run.run() in the window's own process: show(Picture) for each picture. command() may come from any thread."""

    def __init__(self, show, name='camera', whole=None, zoom=1):
        self.show, self.name, self.whole, self.zoom = show, name, whole, zoom
        self.orders, self.lent, self.view, self.skip = queue.SimpleQueue(), [], None, 0
        self.settings, self.work = {}, None

    @property
    def crop(self):
        """Settings for the camera element that start it with the zoom and what set() had"""
        zoom = 'scaler-crop="<%d,%d,%d,%d>" ' % window(self.whole, self.zoom) if self.whole and self.zoom > 1 else ''
        return zoom + ''.join(f'{name}="{value}" ' for name, value in self.settings.items())

    def command(self, text):
        self.orders.put(text)

    def set(self, settings):
        """Other settings of the camera element, in this order. Values without spaces."""
        self.settings = settings
        for name, value in settings.items():
            self.command(f'set {name} {value}')

    def magnify(self, zoom):
        self.command(f'zoom {zoom:.3f}')

    def focus(self, spot):
        """Focus and exposure follow this point of the sensor's picture, None: they choose."""
        self.command('focus' + ''.join(f' {v:.4f}' for v in spot or ()))

    def hold(self):
        """Exposure and white balance stay as they are now. Returns the exposure time in us and the gain, if they are known."""
        self.set({'exposure-time-mode': 'manual', 'analogue-gain-mode': 'manual', 'awb-enable': 'false'})
        return None, None

    def attach(self, pipe):
        self.view = View(pipe, self.name, self.whole)
        self.view.zoom = self.zoom
        if not self.view.camera or not self.view.sink:
            raise RuntimeError('Preview sink unavailable')
        if self.work:
            self.view.change(self.work)

    def refresh(self):
        """Waits for the next picture, at most 45 ms."""
        sample = self.view.picture(.045)
        if self.view.whole != self.whole:
            self.whole = self.view.whole
            if self.zoom > 1:
                # Not known at the start. The camera has eight pictures under way without the zoom.
                self.view.command(f'zoom {self.zoom}')
                self.skip = 10
        while self.whole and not self.orders.empty():
            self.view.command(self.orders.get())
        if sample and self.skip:
            self.skip -= 1
            self.view.unref(sample)
        elif sample:
            # Hold only the newest one, a 4K recording needs all others. The one before goes to the end of the
            # camera's queue, so the window has it for long enough.
            self.lent.append(sample)
            self.show(Picture(*self.view.layout(sample)))
            if len(self.lent) > 1:
                self.view.unref(self.lent.pop(0))

    def detach(self):
        while self.lent:
            self.view.unref(self.lent.pop())
        if self.view:
            self.view.close()


def serve(description, channel, stop, pipe_out):
    ptr, gst, glib = c.c_void_p, c.CDLL('libgstreamer-1.0.so.0'), c.CDLL('libglib-2.0.so.0')

    def bind(name, result, *args):
        f = getattr(gst, 'gst_' + name)
        f.restype, f.argtypes = result, args
        return f

    state = bind('element_set_state', c.c_int, ptr, c.c_int)
    poll = bind('bus_timed_pop_filtered', ptr, ptr, c.c_uint64, c.c_uint)
    release = bind('object_unref', None, ptr)
    err, bus, view = c.POINTER(Error)(), None, None
    lent, number = {}, 0
    bind('init', None, ptr, ptr)(None, None)
    pipe = bind('parse_launch', ptr, c.c_char_p, c.POINTER(type(err)))(description.encode(), c.byref(err))
    try:
        if err or not pipe:
            raise RuntimeError(err.contents.message.decode() if err else 'empty pipeline')
        bus = bind('element_get_bus', ptr, ptr)(pipe)
        view = View(pipe)
        if not state(pipe, 4):
            raise RuntimeError('camera start failed')
        while True:
            message = poll(bus, 0, 3)       # EOS or ERROR
            if message:
                bind('message_unref', None, ptr)(message)
                raise RuntimeError('camera stopped')
            while ready := select.select([stop, channel], [], [], 0)[0]:
                if stop in ready:
                    return
                data = channel.recv(64)
                if not data:
                    return
                if data[0] == 0:
                    view.unref(lent.pop(int.from_bytes(data[1:5], 'little')))
                else:
                    view.command(data.decode())
            sample = view.picture(.015)
            if not sample:
                continue
            if len(lent) == LENT:
                view.unref(sample)      # The window is behind. The next picture is newer.
                continue
            pixels = view.pixels(sample)
            if pixels:
                view.unref(sample)
                pipe_out.write(pixels)
                pipe_out.flush()
                continue
            number = (number + 1) % 2**32
            lent[number] = sample
            fd, *places = view.layout(sample)
            socket.send_fds(channel, [HEAD.pack(number, *places, moment)], [fd])
    finally:
        if view:
            for sample in lent.values():
                view.unref(sample)
        if pipe:
            state(pipe, 1)      # NULL
        if view:
            view.close()
        for thing in (bus, pipe):
            if thing:
                release(thing)
        if err:
            glib.g_error_free(err)


if __name__ == '__main__':
    # Full picture 4000 wide at 100,40: twice the size in the middle, and a field near its corner
    assert window((100, 40, 4000, 3000)) == (100, 40, 4000, 3000)
    assert window((100, 40, 4000, 3000), 2) == (1100, 790, 2000, 1500)
    assert window((100, 40, 4000, 3000), 2, (0, .5)) == (1100, 1446, 250, 186)
    print('ok')
