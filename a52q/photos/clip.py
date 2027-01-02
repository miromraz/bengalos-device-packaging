#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Quick take: a clip with sound from the viewfinder for as long as the shutter button is held, as in Samsung's camera app.
Size (1440 x 1080 for a 4:3 photo) and bit rate are stock's. Run as a program, this is the recorder: pictures come in through a pipe.
"""
import ctypes as c
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time

import camera_view

LIMIT = 3600            # seconds, and never more than the disk has
PROGRAM = __file__
STEPS = 128, 32         # what the encoder wants width and height to be a multiple of
TURNS = {1: 0, 6: -90, 3: 180, 8: 90}       # Exif's word to degrees to the left
SOUND = 'pulsesrc ! audio/x-raw,format=S16LE,rate=48000,channels=2 ! queue name=microphone max-size-time=3000000000 ! audioconvert ! voaacenc bitrate=256000 ! aacparse ! queue name=sound ! mux.'
ENCODER = 'v4l2h264enc extra-controls="controls,video_bitrate=13000000,video_gop_size=30"'
# MP4 does not take two pictures in the same millisecond.
APART = r'setts=ts=if(eq(N\,0)\,TS\,max(TS\,PREV_OUTDTS+1))'


def pipeline(w, h, target):
    return f'''appsrc name=pictures is-live=true format=time max-buffers=30 leaky-type=upstream
        caps="video/x-raw,format=NV12,width={w},height={h},framerate=30/1,colorimetry=(string)1:4:7:1" !
        queue max-size-buffers=4 ! {ENCODER} ! video/x-h264,level=(string)4 ! h264parse ! queue max-size-time=5000000000 ! mux.
        {SOUND}
        matroskamux name=mux ! filesink location="{target}"'''


def cut(picture, part, size, mirrored):
    """The middle of an NV12 picture, as large as part, at the top left of one that the encoder takes"""
    pixels, width, height, (luma, stride, chroma, stride2) = picture
    (w, h), pixels, rows = part, memoryview(pixels), []
    left, top = ((a - b) // 4 * 2 for a, b in zip((width, height), part))
    gap = b'\x80' * (size[0] - w)
    for start, step, first, count, room in (luma, stride, top, h, size[1]), (chroma, stride2, top // 2, h // 2, size[1] // 2):
        lines = [start + (first + y) * step + left for y in range(count)]
        for at in reversed(lines) if mirrored else lines:
            rows += pixels[at:at + w], gap
        rows += rows[-2:] * (room - count)
    return b''.join(rows)


def ready():
    """A recorder that loads everything while the finger waits for the clip to begin, which takes it 0.4 s"""
    return subprocess.Popen([sys.executable, PROGRAM, 'record'], stdin=subprocess.PIPE)


class Pictures:
    """For gst_run.run(): what comes in through the pipe, each picture after its moment"""
    def __init__(self, size, stop):
        self.size, self.stop, self.source, self.sound = size, stop, None, None

    def take(self):
        moment, picture = int.from_bytes(sys.stdin.buffer.read(8), 'little'), sys.stdin.buffer.read(self.size)
        return (moment, picture) if len(picture) == self.size else None

    def attach(self, pipe):
        self.g, app = c.CDLL('libgstreamer-1.0.so.0'), c.CDLL('libgstapp-1.0.so.0')
        for f, result, *args in ((self.g.gst_bin_get_by_name, c.c_void_p, c.c_void_p, c.c_char_p),
                                 (self.g.gst_element_get_static_pad, c.c_void_p, c.c_void_p, c.c_char_p),
                                 (self.g.gst_pad_has_current_caps, c.c_int, c.c_void_p),
                                 (self.g.gst_object_unref, None, c.c_void_p),
                                 (self.g.gst_system_clock_obtain, c.c_void_p),
                                 (self.g.gst_pipeline_use_clock, None, c.c_void_p, c.c_void_p),
                                 (self.g.gst_element_set_start_time, None, c.c_void_p, c.c_uint64),
                                 (self.g.gst_element_set_base_time, None, c.c_void_p, c.c_uint64),
                                 (self.g.gst_buffer_new_memdup, c.c_void_p, c.c_char_p, c.c_size_t),
                                 (app.gst_app_src_push_buffer, c.c_int, c.c_void_p, c.c_void_p)):
            f.restype, f.argtypes = result, args
        # The clock of the moments, CLOCK_MONOTONIC. The microphone's would be used else.
        clock = self.g.gst_system_clock_obtain()
        self.g.gst_pipeline_use_clock(pipe, clock)
        self.g.gst_object_unref(clock)
        self.push = app.gst_app_src_push_buffer
        self.source = self.g.gst_bin_get_by_name(pipe, b'pictures')
        sound = self.g.gst_bin_get_by_name(pipe, b'sound')
        self.sound = self.g.gst_element_get_static_pad(sound, b'src')
        self.g.gst_object_unref(sound)
        # The file begins with the first picture, which is older than this recorder. Without a start time the pipeline keeps the base time.
        self.first = self.take()
        if not self.first:
            raise RuntimeError('no picture came')
        self.begin = self.first[0]
        self.g.gst_element_set_start_time(pipe, 2**64 - 1)
        self.g.gst_element_set_base_time(pipe, self.begin)

    def refresh(self):
        new, self.first = self.first or self.take(), None
        if not new:
            # matroskamux never ends if one of its inputs ends before it began. The microphone needs up to half a second.
            # Its sound comes 0.15 s later than the pictures. What is too much goes at the end.
            time.sleep(.2)
            if self.g.gst_pad_has_current_caps(self.sound):
                self.stop.set()
            return
        moment, picture = new
        if moment >= self.begin:
            buffer = self.g.gst_buffer_new_memdup(picture, self.size)
            camera_view.Buffer.from_address(buffer).pts = moment - self.begin
            if self.push(self.source, buffer):
                raise RuntimeError('the recorder takes no more pictures')

    def detach(self):
        for thing in filter(None, (self.source, self.sound)):
            self.g.gst_object_unref(thing)


class Clip:
    def __init__(self, output, part, orientation, mirrored, tags=(), process=None, look=None):
        """part: how much of the viewfinder's picture the photo would have, width and height. process: from ready(). look: a filter"""
        self.output, self.part, self.orientation, self.mirrored, self.tags = output, part, orientation, mirrored, tags
        self.filter = look
        self.size = [-(-v // step) * step for v, step in zip(part, STEPS)]
        output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.folder = tempfile.TemporaryDirectory(dir=output.parent, prefix='.a52-')
        self.start, self.process, self.failed = time.monotonic(), process or ready(), False
        self.waiting = queue.Queue(30)          # until the recorder is there
        self.writer = threading.Thread(target=self.write, daemon=True)
        self.writer.start()

    @property
    def count(self):
        """What the shutter button shows"""
        seconds = int(time.monotonic() - self.start)
        return f'{seconds // 60}:{seconds % 60:02}'

    @property
    def over(self):
        disk, capture = os.statvfs(self.output.parent), Path(self.folder.name, 'capture.mkv')
        need = (500 << 20) + (capture.stat().st_size if capture.exists() else 0)       # the finished clip is a second copy
        return self.failed or time.monotonic() - self.start > LIMIT or disk.f_bavail * disk.f_frsize < need

    def look(self, *picture):
        """Gets every picture of the viewfinder."""
        try:
            self.waiting.put_nowait((camera_view.moment or time.monotonic_ns(), picture))
        except queue.Full:
            pass

    def write(self):
        try:
            self.process.stdin.write('{} {} {}/capture.mkv\n'.format(*self.size, self.folder.name).encode())
            with open(os.memfd_create('picture'), 'r+b', buffering=0) as sheet:
                while pair := self.waiting.get():
                    moment, picture = pair
                    picture = cut(picture, self.part, self.size, self.mirrored)
                    if self.filter:
                        os.pwrite(sheet.fileno(), picture, 0)
                        self.filter.apply_nv12(f'/proc/self/fd/{sheet.fileno()}', *self.size)
                        picture = os.pread(sheet.fileno(), len(picture), 0)
                    self.process.stdin.write(moment.to_bytes(8, 'little'))
                    self.process.stdin.write(picture)
        except OSError:
            self.failed = True
            while self.waiting.get():
                pass

    def finish(self):
        """The file, or None. Takes as long as the last pictures need."""
        self.waiting.put(None)
        self.writer.join()
        with self.folder as folder:
            try:
                self.process.communicate(timeout=20)
                if self.process.returncode:
                    raise OSError('the recorder failed')
                capture, clip = f'{folder}/capture.mkv', f'{folder}/clip.mp4'
                # The microphone starts first. Both keep the recorder's clock.
                first = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time', '-read_intervals', '%+#1',
                                        '-of', 'csv=p=0', capture], capture_output=True, text=True, timeout=20, check=True).stdout.strip(',\n ')
                subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-copyts', '-display_rotation:v:0', str(TURNS[self.orientation]),
                                '-i', capture, '-ss', first, '-shortest', '-c', 'copy', '-bsf:v', f'h264_metadata=crop_right={self.size[0] - self.part[0]}:crop_bottom='
                                f'{self.size[1] - self.part[1]}:video_full_range_flag=1:matrix_coefficients=6:transfer_characteristics=13:colour_primaries=1,{APART}', '-color_range:v', 'pc', '-colorspace:v', 'smpte170m',
                                '-color_trc:v', 'iec61966-2-1', '-color_primaries:v', 'bt709', '-movflags', '+faststart', *self.tags, clip],
                               timeout=120, check=True)
                with open(clip, 'rb') as done:
                    os.fsync(done.fileno())
                os.chmod(clip, 0o600)
                os.link(clip, self.output)
                return self.output
            except (OSError, subprocess.SubprocessError) as error:
                self.process.kill()
                self.process.wait()
                print(f'Quick take: {error}', file=sys.stderr, flush=True)
                return None


def main():
    import gst_run
    g = c.CDLL('libgstreamer-1.0.so.0')
    g.gst_init(None, None)
    g.gst_parse_launch(pipeline(*STEPS, '/dev/null').encode(), None)     # only for the plugins, they take the longest
    w, h, target = sys.stdin.buffer.readline().decode().rstrip('\n').split(' ', 2)
    w, h = int(w), int(h)
    stop = threading.Event()
    gst_run.run(pipeline(w, h, target), LIMIT + 60, on_frame=Pictures(w * h * 3 // 2, stop), stop=stop)


if __name__ == '__main__':
    main()
