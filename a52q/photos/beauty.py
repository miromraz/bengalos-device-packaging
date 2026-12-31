# SPDX-License-Identifier: GPL-3.0-or-later
"""The beauty engine of the stock camera app, in a closed box: for faces in the viewfinder and the photo."""
import ctypes
import mmap
import os
from pathlib import Path
import select
import subprocess
import sys

import filters
import portrait

ROOT = Path.home() / '.local/lib/a52-beauty/root'
LEVELS = 'Smoothness', 'Skin tone', 'Jawline', 'Eyes'       # 0 to STRONGEST
STRONGEST = 8
STOCK = {'front': [2, 0, 0, 0], 'back': [0, 0, 0, 0]}       # the stock app's choice in Europe


class Live:
    """The engine beside a viewfinder. After any error the pictures go on as they are."""

    def __init__(self, width, height, *side):
        size = width * height * 3 // 2
        self.off, self.file = False, os.memfd_create('beauty')
        os.truncate(self.file, size)
        self.map = mmap.mmap(self.file, size)
        self.pixels = (ctypes.c_char * size).from_buffer(self.map)
        self.process = subprocess.Popen(portrait.sandbox(ROOT, '/h/beauty', self.file, width, height, *side), bufsize=0,
                                        pass_fds=(self.file,), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def __call__(self, levels, pixels):
        """The changed picture. Its memory is used again for the next one."""
        if self.off:
            return pixels
        self.map[:] = pixels        # the ctypes array would copy byte by byte
        try:
            self.process.stdin.write(bytes(levels))
            if not select.select([self.process.stdout], [], [], 3)[0] or not self.process.stdout.read(1):
                raise OSError('the program ended')
        except OSError as error:
            print('beauty: viewfinder without it:', error, file=sys.stderr, flush=True)
            self.off = True
            return pixels
        return self.pixels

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

    @property
    def side(self):
        """Front or not, and the edge of the sensor's picture where the heads are: 0 left, 2 right"""
        return (1, 2) if self.front else (0, 0)

    def show(self, pixels, width, height, planes):
        tight = 0, width, width * height, width
        if tuple(planes) != tight:
            pixels = b''.join(pixels[start + n * row:start + n * row + width] for start, row, rows in
                              ((planes[0], planes[1], height), (planes[2], planes[3], height // 2)) for n in range(rows))
        self.live = self.live or Live(width, height, *self.side)
        pixels = self.live(self.levels, pixels)
        return (self.then or Plain()).show(pixels, width, height, tight)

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
                portrait.blur(ROOT, '/h/beauty', (photo.fileno(),), width // small, height // small, *self.side, *self.levels, self.iso)
        except (OSError, subprocess.SubprocessError) as error:
            print('beauty: photo without it:', error, file=sys.stderr, flush=True)
        if self.then:
            self.then.apply_nv12(path, width, height)
