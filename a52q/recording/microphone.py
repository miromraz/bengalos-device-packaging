# SPDX-License-Identifier: GPL-3.0-or-later
"""
The sound of a clip as on the stock phone, whose own code makes voices up to 27 dB louder and holds loud sounds down. It runs in a
closed box. gst_run lets it change what comes out of the queue 'microphone', which has to be 48 kHz, S16LE and two channels.
"""
import ctypes as c
from pathlib import Path
import shutil
import struct
import subprocess
import sys

ROOT = Path.home() / '.local/lib/a52-sound/root'
BOX = ['bwrap', '--unshare-all', '--ro-bind', ROOT, '/', '--dev', '/dev', '--proc', '/proc', '--clearenv', '/h/sound']
LATE = 20_500_000       # ns from a sound to the same sound in the answer
CODER = 33_333_333      # ns: voaacenc puts 1600 samples in front of the first sound and does not say so
FRAME = 4               # bytes


class Info(c.Structure):
    _fields_ = [('type', c.c_uint), ('id', c.c_ulong), ('data', c.c_void_p)]


class Voice:
    """Changes the sound of a pipeline until close(). After any fault the sound goes on as it is."""
    process = None

    def __init__(self, pipe, bind):
        ptr = c.c_void_p
        queue = bind('bin_get_by_name', ptr, ptr, c.c_char_p)(pipe, b'microphone')
        if not queue:
            return
        pad, box = bind('element_get_static_pad', ptr, ptr, c.c_char_p)(queue, b'src'), (ROOT / 'h/sound').is_file() and bool(shutil.which(BOX[0]))
        bind('pad_set_offset', None, ptr, c.c_int64)(pad, -CODER - LATE * box)
        if box:
            self.open(pad, bind)
        for thing in pad, queue:
            bind('object_unref', None, ptr)(thing)

    def open(self, pad, bind):
        ptr = c.c_void_p
        self.size = bind('buffer_get_size', c.c_size_t, ptr)
        self.extract = bind('buffer_extract', c.c_size_t, ptr, c.c_size_t, ptr, c.c_size_t)
        self.fill = bind('buffer_fill', c.c_size_t, ptr, c.c_size_t, c.c_char_p, c.c_size_t)
        self.own = bind('mini_object_make_writable', ptr, ptr)
        self.process = subprocess.Popen(BOX, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.call = c.CFUNCTYPE(c.c_int, ptr, c.POINTER(Info), ptr)(self.change)
        bind('pad_add_probe', c.c_ulong, ptr, c.c_int, ptr, ptr, ptr)(pad, 16, c.cast(self.call, ptr), None, None)    # every buffer

    def change(self, _pad, info, _data):
        process = self.process
        if process:
            try:
                size = self.size(info[0].data)
                raw = c.create_string_buffer(size)
                self.extract(info[0].data, 0, raw, size)
                process.stdin.write(struct.pack('<i', size // FRAME) + raw.raw)
                process.stdin.flush()
                answer = process.stdout.read(size)
                if len(answer) != size:
                    raise OSError('the program ended')
                info[0].data = self.own(info[0].data)
                self.fill(info[0].data, 0, answer, size)
            except OSError as error:
                print('microphone: the sound stays as it is:', error, file=sys.stderr, flush=True)
                self.close()
        return 1        # GST_PAD_PROBE_OK

    def close(self):
        process, self.process = self.process, None
        if process:
            process.kill()
            process.communicate()
