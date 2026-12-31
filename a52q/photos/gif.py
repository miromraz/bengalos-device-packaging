# SPDX-License-Identifier: GPL-3.0-or-later
"""A GIF from the viewfinder for as long as the shutter button is held down. Speed, length and size as in Samsung's camera app."""
from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import sys
import tempfile
import time

import beauty

PACE, LIMIT, LONG = 5, 30, 640      # pictures a second, pictures, pixels
TURNS = {1: '', 6: 'transpose=clock,', 3: 'hflip,vflip,', 8: 'transpose=cclock,'}


class Gif:
    def __init__(self, output, part, orientation, mirrored):
        """part: how much of the camera's picture the photo would have, width and height"""
        self.output, self.count, self.next = output, 0, 0
        output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        w, h = part
        scale = LONG / max(w, h)
        size = [round(v * scale / 2) * 2 for v in part]
        if orientation in (6, 8):
            size.reverse()
        # Each picture has its own colours.
        self.looks = (f'crop={w}:{h},{"vflip," * mirrored}{TURNS[orientation]}scale={size[0]}:{size[1]}:in_range=full:in_color_matrix=bt601,split[a][b];'
                      '[a]palettegen=stats_mode=single[p];[b][p]paletteuse=new=1')
        self.process = self.file = None
        self.writer = ThreadPoolExecutor(1)

    @property
    def over(self):
        return self.count == LIMIT

    def look(self, pixels, width, height, planes):
        """Gets every picture of the viewfinder."""
        now = time.monotonic()
        if now < self.next or self.count == LIMIT or self.writer is None:
            return
        self.next = max(self.next, now - .1) + 1 / PACE
        self.count += 1
        self.writer.submit(self.write, pixels, width, height, planes)

    def write(self, pixels, width, height, planes):
        if not self.process:
            self.file = tempfile.NamedTemporaryFile(dir=self.output.parent, prefix='.a52-', suffix='.gif')
            self.process = subprocess.Popen(
                ['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'nv12', '-s', f'{width}x{height}', '-r', str(PACE), '-i', '-',
                 '-lavfi', self.looks, '-loop', '0', self.file.name], stdin=subprocess.PIPE)
        self.process.stdin.write(beauty.tight(pixels, width, height, planes))

    def finish(self):
        """The file, or None. Takes as long as the last pictures need."""
        writer, self.writer = self.writer, None
        writer.shutdown()
        if not self.process:
            return None
        with self.file:
            try:
                self.process.communicate(timeout=20)
                if self.process.returncode:
                    raise OSError('the converter failed')
                os.fsync(self.file.fileno())
                os.link(self.file.name, self.output)
                return self.output
            except (OSError, subprocess.SubprocessError) as error:
                self.process.kill()
                print(f'GIF: {error}', file=sys.stderr, flush=True)
                return None
