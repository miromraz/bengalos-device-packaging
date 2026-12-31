# SPDX-License-Identifier: GPL-3.0-or-later
"""The beauty engines of the stock camera app, in a closed box: for faces in the viewfinder, the photo and the video."""
import ctypes
import fcntl
import mmap
import os
from pathlib import Path
import select
import struct
import subprocess
import sys
import threading

import filters

SYNC = 0x40086200       # DMA_BUF_IOCTL_SYNC
ROOT = Path.home() / '.local/lib/a52-beauty/root'
LEVELS = 'Smoothness', 'Skin tone', 'Jawline', 'Eyes'       # 0 to STRONGEST
STRONGEST = 8
STOCK = {'front': [2, 0, 0, 0], 'back': [0, 0, 0, 0]}       # the stock app's choice in Europe


def sandbox(root, program, *numbers):
    """The private programs run without network or devices. A box with a place for it also sees what processors there are."""
    cpu = '/sys/devices/system/cpu'
    return ['bwrap', '--die-with-parent', '--unshare-all', '--ro-bind', root, '/', '--dev', '/dev', '--proc', '/proc',
            *(['--ro-bind', cpu, cpu] if Path(f'{root}{cpu}').is_dir() else []), '--clearenv', program, *map(str, numbers)]


def tight(pixels, width, height, planes):
    """The rows of an NV12 picture without gaps, and without the rest of the last memory page"""
    if tuple(planes) == (0, width, width * height, width):
        return pixels[:width * height * 3 // 2]
    return b''.join(pixels[start + n * row:start + n * row + width] for start, row, rows in
                    ((planes[0], planes[1], height), (planes[2], planes[3], height // 2)) for n in range(rows))


def change(root, program, fds, *numbers):
    """Changes the photo in place."""
    subprocess.run(sandbox(root, program, *fds, *numbers), pass_fds=fds, stdin=subprocess.DEVNULL, check=True, timeout=20)


class Box:
    """A program that answers questions, started by the first one"""

    def __init__(self, root, program):
        self.root, self.program, self.lock, self.process = root, program, threading.Lock(), None

    def ask(self, *parts):
        """Called with the lock. Returns a function that reads so many bytes of the answer."""
        if not self.process:
            # For Linux the parent is the thread, and that one may end after its question. The program ends with its input.
            box = [part for part in sandbox(self.root, self.program) if part != '--die-with-parent']
            self.process = subprocess.Popen(box, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        for part in parts:
            self.process.stdin.write(part)
        self.process.stdin.flush()
        out = self.process.stdout

        def read(size):
            data = out.read(size)
            if len(data) != size:
                raise OSError('the program ended')
            return data

        return read

    def close(self):
        with self.lock:
            if self.process:
                self.process.kill()
                self.process.communicate()
            self.process = None


class Live:
    """The engine beside a viewfinder. After any error the pictures go on as they are."""

    def __init__(self, width, height, *side):
        size = width * height * 3 // 2
        self.off, self.file = False, os.memfd_create('beauty')
        os.truncate(self.file, size)
        self.map = mmap.mmap(self.file, size)
        self.pixels = (ctypes.c_char * size).from_buffer(self.map)
        self.process = subprocess.Popen(sandbox(ROOT, '/h/beauty', self.file, width, height, *side), bufsize=0,
                                        pass_fds=(self.file,), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def __call__(self, levels, pixels):
        """The changed picture. Its memory is used again for the next one."""
        if self.off:
            return pixels
        self.map[:] = pixels        # the ctypes array would copy byte by byte
        return self.pixels if self.run(levels) else pixels

    def run(self, levels):
        """Changes the picture in 'map', false if that failed."""
        try:
            self.process.stdin.write(bytes(levels))
            if not select.select([self.process.stdout], [], [], 3)[0] or not self.process.stdout.read(1):
                raise OSError('the program ended')
        except OSError as error:
            print('beauty: viewfinder without it:', error, file=sys.stderr, flush=True)
            self.off = True
        return not self.off

    def close(self):
        self.process.kill()
        self.process.communicate()
        os.close(self.file)


class Plain(filters.Look):
    """The picture as it is"""

    def paint(self, own, parts, _width, _height, photo=False):
        for part, target, w, h in parts:
            own.draw(target, w, h, filters.START + b'void main() { give(camera(at)); }', 0, part=part)


class Beauty(filters.Look):
    """Changes the faces, then the picture goes on to another look. On Front it also corrects the skin tone at level 0."""
    front, levels, then = True, STOCK['front'], None
    iso = 200           # publish() of a52-photo tells the photo's
    live = None
    turn = 0            # of the phone to the right, in degrees

    @property
    def side(self):
        """Front or not, and the edge of the sensor's picture where the heads are: left, top, right, bottom"""
        return (1, (2 + self.turn // 90) % 4) if self.front else (0, -self.turn // 90 % 4)

    def show(self, pixels, width, height, planes):
        if self.live and self.began != self.side:
            self.close()
        self.began = self.side
        self.live = self.live or Live(width, height, *self.side)
        pixels = self.live(self.levels, tight(pixels, width, height, planes))
        return (self.then or Plain()).show(pixels, width, height, (0, width, width * height, width))

    def close(self):
        """The viewfinder has ended or changes to another camera."""
        if self.live:
            self.live.close()
        self.live = None

    def apply_nv12(self, path, width, height):
        """Called with the finished photo before it becomes a JPEG."""
        small = 2 if os.path.getsize(path) == width * height * 3 // 8 else 1    # in little light it gets its size later
        try:
            with open(path, 'r+b') as photo:
                change(ROOT, '/h/beauty', (photo.fileno(),), width // small, height // small, *self.side, *self.levels, self.iso)
        except (OSError, subprocess.SubprocessError) as error:
            print('beauty: photo without it:', error, file=sys.stderr, flush=True)
        if self.then:
            self.then.apply_nv12(path, width, height)


class Film(filters.Film):
    """Also smooths the skin in a video, before the filter. 'level' may be set at any time, 0 to STRONGEST."""
    level, live = 0, None

    def __call__(self, file, width, height, luma, luma_row, chroma, chroma_row):
        if self.level and luma_row == chroma_row:
            self.live = self.live or Live(luma_row, height)
            size = luma_row * height
            if not self.live.off:
                try:
                    fcntl.ioctl(file, SYNC, struct.pack('=Q', 3))       # start reading and writing
                    with mmap.mmap(file, chroma + size // 2) as picture, memoryview(picture) as pixels:
                        self.live.map[:size] = pixels[luma:luma + size]
                        self.live.map[size:] = pixels[chroma:]
                        if self.live.run([self.level]):
                            pixels[luma:luma + size] = self.live.map[:size]
                            pixels[chroma:] = self.live.map[size:]
                    fcntl.ioctl(file, SYNC, struct.pack('=Q', 7))       # end
                except (OSError, ValueError) as error:
                    print('beauty: video without it:', error, file=sys.stderr, flush=True)
                    self.live.off = True
        super().__call__(file, width, height, luma, luma_row, chroma, chroma_row)

    def clear(self):
        if self.live:
            self.live.close()
        self.live = None
        super().clear()

    def photo(self):
        """What changes a photo during the recording, or None"""
        return Snap(self.level, self.look) if self.level else self.look


class Snap:
    """Smoother skin for a photo during a video, then the filter"""

    def __init__(self, level, then):
        self.level, self.then = level, then

    def apply_nv12(self, path, width, height):
        try:
            with open(path, 'r+b') as photo:
                change(ROOT, '/h/beauty', (photo.fileno(),), width, height, self.level)
        except (OSError, subprocess.SubprocessError) as error:
            print('beauty: photo without it:', error, file=sys.stderr, flush=True)
        if self.then:
            self.then.apply_nv12(path, width, height)
