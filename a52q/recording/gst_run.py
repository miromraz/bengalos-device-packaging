"""Small single-pipeline runner for BengalOS images without gst-launch or GI."""
import ctypes as c
import itertools
import sys
import time

import microphone


class Error(c.Structure):
    _fields_ = [('domain', c.c_uint), ('code', c.c_int), ('message', c.c_char_p)]


def viewer(pipe, bind, on_frame, frame_bytes):
    """Pull at most one RGB frame per poll. The dropping appsink bounds latency."""
    app = c.CDLL("libgstapp-1.0.so.0")
    ptr, size = c.c_void_p, c.c_size_t
    pull = app.gst_app_sink_try_pull_sample
    pull.restype, pull.argtypes = ptr, [ptr, c.c_uint64]
    buffer = bind('sample_get_buffer', ptr, ptr)
    extract = bind('buffer_extract', size, ptr, size, ptr, size)
    unref = bind('sample_unref', None, ptr)
    target = c.create_string_buffer(frame_bytes)
    sink = bind('bin_get_by_name', ptr, ptr, c.c_char_p)(pipe, b'view')
    if not sink:
        raise RuntimeError('Preview sink unavailable')

    def refresh():
        sample = pull(sink, 0)
        if sample:
            try:
                if extract(buffer(sample), 0, target, len(target)) != len(target):
                    raise RuntimeError('Short preview frame')
                on_frame(target.raw)
            finally:
                unref(sample)

    return sink, refresh


def shutter(pipe, bind, shots):
    """Copy one complete camera buffer on demand. Never hold it during JPEG encoding."""
    ptr, size = c.c_void_p, c.c_size_t
    pull = c.CDLL("libgstapp-1.0.so.0").gst_app_sink_try_pull_sample
    pull.restype, pull.argtypes = ptr, [ptr, c.c_uint64]
    unref = bind('sample_unref', None, ptr)
    buffer = bind('sample_get_buffer', ptr, ptr)
    length = bind('buffer_get_size', size, ptr)
    extract = bind('buffer_extract', size, ptr, size, ptr, size)
    sink = bind('bin_get_by_name', ptr, ptr, c.c_char_p)(pipe, b'photo')
    if not sink:
        raise RuntimeError('Photo sink unavailable')

    def check(*, stopping=False):
        if not shots.requested.is_set():
            return
        shots.requested.clear()
        # During recording wait for a fresh frame. At stop use the last
        # buffered one, without extending capture or waiting for the camera.
        sample = pull(sink, 0)
        if not stopping:
            if sample:
                unref(sample)
            sample = pull(sink, 100_000_000)
        data = None
        if sample:
            try:
                buf = buffer(sample)
                if length(buf) == shots.size:
                    target = c.create_string_buffer(shots.size)
                    if extract(buf, 0, target, shots.size) == shots.size:
                        data = target
            finally:
                unref(sample)
        shots.deliver(data)

    return sink, check


def thin(pipe, bind, every):
    """Only every n-th picture gets to the encoder. Keep the answer until the pipeline is gone."""
    ptr, count = c.c_void_p, itertools.count()

    @c.CFUNCTYPE(c.c_int, ptr, ptr, ptr)
    def choose(*_):
        return next(count) % every == 0         # GST_PAD_PROBE_OK or _DROP

    encoder = bind('bin_get_by_name', ptr, ptr, c.c_char_p)(pipe, b'encoder')
    pad = bind('element_get_static_pad', ptr, ptr, c.c_char_p)(encoder, b'sink')
    bind('pad_add_probe', c.c_ulong, ptr, c.c_int, ptr, ptr, ptr)(pad, 16, c.cast(choose, ptr), None, None)     # every buffer
    for thing in pad, encoder:
        bind('object_unref', None, ptr)(thing)
    return choose


def run(description, seconds=None, *, on_frame=None, stop=None, after_eos=None,
        frame_bytes=288 * 512 * 3, shots=None, allow_eos=False, every=1):
    """Return False if cancelled before startup, otherwise wait for EOS."""
    if stop is not None and stop.is_set():
        return False
    g = c.CDLL("libgstreamer-1.0.so.0")
    ptr, err = c.c_void_p, c.POINTER(Error)()

    def bind(name, result, *args):
        f = getattr(g, 'gst_' + name)
        f.restype, f.argtypes = result, args
        return f

    bind('init', None, ptr, ptr)(None, None)
    direct = hasattr(on_frame, 'attach')     # camera_view.Direct
    parse = bind('parse_launch', ptr, c.c_char_p, c.POINTER(type(err)))
    state = bind('element_set_state', c.c_int, ptr, c.c_int)
    poll = bind('bus_timed_pop_filtered', ptr, ptr, c.c_uint64, c.c_uint)
    release = bind('object_unref', None, ptr)
    bus = msg = sink = photo_sink = voice = None
    debug = c.c_char_p()
    glib = c.CDLL("libglib-2.0.so.0")
    pipe = parse(description.encode(), c.byref(err))
    try:
        # A missing element can leave a non-null partial pipeline.
        if err or not pipe:
            raise RuntimeError(err.contents.message.decode() if err else 'empty pipeline')
        voice = microphone.Voice(pipe, bind)
        choose = every > 1 and thin(pipe, bind, every)      # noqa: F841
        bus = bind('element_get_bus', ptr, ptr)(pipe)
        if direct:
            on_frame.attach(pipe)
            refresh = on_frame.refresh
        elif on_frame:
            sink, refresh = viewer(pipe, bind, on_frame, frame_bytes)
        if shots:
            photo_sink, check_photo = shutter(pipe, bind, shots)
        # The window can lose focus during parsing or preview setup.
        # Once playing, keep the normal EOS path so audio and video drain.
        if stop is not None and stop.is_set():
            return False
        ready = state(pipe, 4)  # PLAYING
        timeout = seconds if seconds is not None else 180
        start = time.monotonic()
        deadline = start + timeout
        interactive = on_frame or stop or shots
        while True:
            left = max(0, deadline - time.monotonic())
            wait = 0 if direct else min(left, 0.045) if interactive else left
            msg = poll(bus, int(wait * 1e9) if ready else 0, 3)  # EOS or ERROR
            if msg or not ready or time.monotonic() >= deadline or (stop and stop.is_set()):
                break
            if shots:
                check_photo()
            if on_frame:
                refresh()
        requested = not msg and ready and seconds is not None
        if shots:
            shots.close_requests()
            if requested:
                check_photo(stopping=True)
        if requested:
            eos = bind('event_new_eos', ptr)()
            if not bind('element_send_event', c.c_int, ptr, ptr)(pipe, eos):
                raise RuntimeError('EOS rejected')
            msg = poll(bus, 10_000_000_000, 3)
        if not msg:
            raise RuntimeError('startup failed' if not ready else 'EOS timeout')
        if not bind('message_has_name', c.c_int, ptr, c.c_char_p)(msg, b'GstMessageError'):
            if bind('message_get_structure', ptr, ptr)(msg):
                raise RuntimeError('unexpected structured message')
            if not ready or (seconds is not None and not requested and not allow_eos):
                raise RuntimeError('premature EOS')
            if after_eos:
                after_eos(pipe, bind)
            return

        bind('message_parse_error', None, ptr, c.POINTER(type(err)), c.POINTER(c.c_char_p))(
            msg, c.byref(err), c.byref(debug))
        raise RuntimeError(err.contents.message.decode() + ' ' + (debug.value or b'').decode(errors='replace'))
    finally:
        if debug:
            glib.g_free(debug)
        if err:
            glib.g_error_free(err)
        if direct:
            on_frame.detach()
        if voice:
            voice.close()       # Before the pipeline stops, which waits for it.
        if pipe:
            state(pipe, 1)  # NULL
            release(pipe)
        if photo_sink:
            release(photo_sink)
        if sink:
            release(sink)
        if bus:
            release(bus)
        if msg:
            bind('message_unref', None, ptr)(msg)


if __name__ == '__main__':
    run(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else None)
