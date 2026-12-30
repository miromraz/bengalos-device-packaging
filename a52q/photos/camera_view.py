# SPDX-License-Identifier: GPL-3.0-or-later
"""Camera process: hand the camera's own NV12 buffers to the window and take zoom and focus from it. ctypes only, no GI.

The channel is a seqpacket socket. To the window: HEAD with a dmabuf, once per picture. From it: b'\\0' and the
number of a picture it is done with, 'zoom 2.5', 'focus .4 .6' (in the shown part of the sensor's picture) or 'focus'.
A pipeline that ends in RGB, for the modes that change the preview, goes to a pipe instead.
"""
import ctypes as c
import re
import select
import socket
import struct

HEAD = struct.Struct('=7I')     # number, width, height, offset and stride of Y, offset and stride of CbCr
LENT = 3                        # The camera has eight buffers and needs some of them.


class Error(c.Structure):
    _fields_ = [('domain', c.c_uint), ('code', c.c_int), ('message', c.c_char_p)]


class Meta(c.Structure):
    """GstVideoMeta"""
    _fields_ = [('flags', c.c_int), ('info', c.c_void_p), ('buffer', c.c_void_p), ('frame_flags', c.c_int),
                ('format', c.c_int), ('id', c.c_int), ('width', c.c_uint), ('height', c.c_uint),
                ('planes', c.c_uint), ('offset', c.c_size_t * 4), ('stride', c.c_int * 4)]


def window(whole, zoom=1, spot=None):
    """The centred part of the picture that a zoom shows, or the focus field around a point of it."""
    x, y, w, h = whole
    x, y, w, h = x + w * (1 - 1 / zoom) / 2, y + h * (1 - 1 / zoom) / 2, w / zoom, h / zoom
    if spot:
        # Samsung's field for a touch: an eighth of the picture
        u, v = (min(max(p, 1 / 16), 15 / 16) for p in spot)
        x, y, w, h = x + w * (u - 1 / 16), y + h * (v - 1 / 16), w / 8, h / 8
    return tuple(int(v) // 2 * 2 for v in (x, y, w, h))


def serve(description, channel, stop, pipe_out):
    ptr = c.c_void_p
    libs = {name: c.CDLL(f'lib{name}-1.0.so.0') for name in ('gstreamer', 'gstapp', 'gstallocators', 'gstvideo')}
    glib, gobject = c.CDLL('libglib-2.0.so.0'), c.CDLL('libgobject-2.0.so.0')

    def bind(name, result, *args, lib='gstreamer'):
        f = getattr(libs[lib], 'gst_' + name)
        f.restype, f.argtypes = result, args
        return f

    pull = bind('app_sink_try_pull_sample', ptr, ptr, c.c_uint64, lib='gstapp')
    unref = bind('sample_unref', None, ptr)
    buffer_of = bind('sample_get_buffer', ptr, ptr)
    memory = bind('buffer_peek_memory', ptr, ptr, c.c_uint)
    length_of = bind('buffer_get_size', c.c_size_t, ptr)
    extract = bind('buffer_extract', c.c_size_t, ptr, c.c_size_t, ptr, c.c_size_t)
    find = bind('buffer_find_memory', c.c_int, ptr, c.c_size_t, c.c_size_t, c.POINTER(c.c_uint),
                c.POINTER(c.c_uint), c.POINTER(c.c_size_t))
    sizes = bind('memory_get_sizes', c.c_size_t, ptr, c.POINTER(c.c_size_t), ptr)
    is_dmabuf = bind('is_dmabuf_memory', c.c_int, ptr, lib='gstallocators')
    fd_of = bind('fd_memory_get_fd', c.c_int, ptr, lib='gstallocators')
    video_meta = bind('buffer_get_video_meta', c.POINTER(Meta), ptr, lib='gstvideo')
    state = bind('element_set_state', c.c_int, ptr, c.c_int)
    poll = bind('bus_timed_pop_filtered', ptr, ptr, c.c_uint64, c.c_uint)
    release = bind('object_unref', None, ptr)
    named = bind('bin_get_by_name', ptr, ptr, c.c_char_p)
    assign = bind('util_set_object_arg', None, ptr, c.c_char_p, c.c_char_p)
    text = bind('value_serialize', ptr, ptr)
    gobject.g_object_get_property.argtypes = [ptr, c.c_char_p, ptr]
    glib.g_free.argtypes = [ptr]

    def whole_picture(camera):
        value = (c.c_uint64 * 3)()
        gobject.g_value_init.argtypes = [ptr, c.c_size_t]
        gobject.g_value_init(value, bind('value_array_get_type', c.c_size_t)())
        gobject.g_object_get_property(camera, b'scaler-crop', value)
        found = text(value)
        try:
            numbers = [int(n) for n in re.findall(r'\d+', re.sub(r'\(\w+\)', '', c.string_at(found).decode()))]
        finally:
            glib.g_free(found)
        return numbers if len(numbers) == 4 else None

    err, pipe, bus, camera, sink = c.POINTER(Error)(), None, None, None, None
    lent, whole, zoom, number = {}, None, 1, 0
    bind('init', None, ptr, ptr)(None, None)
    pipe = bind('parse_launch', ptr, c.c_char_p, c.POINTER(type(err)))(description.encode(), c.byref(err))
    try:
        if err or not pipe:
            raise RuntimeError(err.contents.message.decode() if err else 'empty pipeline')
        bus = bind('element_get_bus', ptr, ptr)(pipe)
        camera, sink = named(pipe, b'camera'), named(pipe, b'view')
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
                    unref(lent.pop(int.from_bytes(data[1:5], 'little')))
                    continue
                name, *numbers = data.decode().split()
                numbers = [float(n) for n in numbers]
                whole = whole or whole_picture(camera)
                if not whole:
                    continue
                if name == 'zoom':
                    zoom = min(max(numbers[0], 1), 10)
                    assign(camera, b'scaler-crop', ('<%d,%d,%d,%d>' % window(whole, zoom)).encode())
                else:
                    if numbers:
                        assign(camera, b'af-windows', ('<<%d,%d,%d,%d>>' % window(whole, zoom, numbers)).encode())
                    assign(camera, b'af-metering', b'windows' if numbers else b'auto')
            sample = pull(sink, 15_000_000)
            if not sample:
                continue
            if len(lent) == LENT:
                unref(sample)       # The window is behind. The next picture is newer.
                continue
            buffer, places, part = buffer_of(sample), [], None
            if not is_dmabuf(memory(buffer, 0)):
                try:
                    pixels = c.create_string_buffer(length_of(buffer))
                    extract(buffer, 0, pixels, len(pixels))
                finally:
                    unref(sample)
                pipe_out.write(pixels.raw)
                pipe_out.flush()
                continue
            meta = video_meta(buffer)
            for plane in (0, 1):
                index, length, skip, start = c.c_uint(), c.c_uint(), c.c_size_t(), c.c_size_t()
                if (not meta or not find(buffer, meta.contents.offset[plane], 1, index, length, skip)
                        or part not in (None, memory(buffer, index))):
                    raise RuntimeError('unexpected picture layout')
                part = memory(buffer, index)
                sizes(part, start, None)
                places += [start.value + skip.value, meta.contents.stride[plane]]
            number = (number + 1) % 2**32
            lent[number] = sample
            socket.send_fds(channel, [HEAD.pack(number, meta.contents.width, meta.contents.height, *places)], [fd_of(part)])
    finally:
        for sample in lent.values():
            unref(sample)
        if pipe:
            state(pipe, 1)      # NULL
        for thing in (camera, sink, bus, pipe):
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
