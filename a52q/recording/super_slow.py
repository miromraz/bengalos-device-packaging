# SPDX-License-Identifier: GPL-3.0-or-later
"""
Super Slow motion, as the stock camera makes it: a second at normal speed, 0.4 s at 240 pictures a second with three more
made between any two of them, and a second at normal speed again. Played at 30 that is 32 times slower.

The viewfinder already runs at 240, so a tap loses nothing. The pictures stay in memory until the clip is made.
"""
from collections import deque
import ctypes
import math
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

import camera_view
import filters
from filters import BYTE, FRAMEBUFFER, R8, RG8, TEXTURE
import hfr
import video_snap

WIDTH, HEIGHT, ROWS = 1280, 720, 736      # the camera adds rows for the encoder
SIZE = WIDTH * ROWS * 3 // 2
FPS, PLAYED, MORE = 240, 30, 4
STEP = FPS // PLAYED
SLOW, AROUND = 96, 30       # pictures: 0.4 s, a second at normal speed before and after it
MEGABITS = 12
FAST = 6, 7                 # the two large cores, there a copy takes 2.2 ms and not 3.7

# --- New pictures ----------------------------------------------------------------------------------------------------

VECTORS = 0x822f, 0x8227        # RG16F
HEAD = b'''#version 330
#extension GL_ARB_texture_gather : require
#extension GL_ARB_shading_language_420pack : require
layout(binding = 0) uniform sampler2D first;
layout(binding = 1) uniform sampler2D second;
layout(binding = 2) uniform sampler2D one;
layout(binding = 3) uniform sampler2D two;
layout(binding = 4) uniform sampler2D more;
uniform float part;
in vec2 at;
out vec4 pixel;

vec2 vector(sampler2D field, ivec2 place) {
    return texelFetch(field, clamp(place, ivec2(0), textureSize(field, 0) - 1), 0).rg;
}
'''
HALF = HEAD + b'''
void main() {
    pixel = texture(first, at);
}'''
# Where each block of 8 x 8 went. Searched in the smallest picture, then followed up to the full size.
SEARCH = HEAD + b'''
const int side = 5;             // times two, four points at once
vec4 own[side * side];
vec2 size = textureSize(first, 0), corner = floor(gl_FragCoord.xy) * 8., guess, best;
float least = 1e9;

float cost(vec2 v) {
    vec4 sum = vec4(0);
    for (int i = 0; i < side * side; i++)
        sum += abs(own[i] - textureGather(second, (corner + 2. * vec2(i % side, i / side) + v) / size));
    return dot(sum, vec4(1)) + distance(v, guess) * .05;
}

void attempt(vec2 v) {
    float sum = cost(v);
    if (sum < least) {
        least = sum;
        best = v;
    }
}

// The lowest point of a V through three costs
float between(float left, float right) {
    float deep = max(left, right) - least;
    return deep > 0. ? clamp((left - right) / (2. * deep), -.5, .5) : 0.;
}

void main() {
    ivec2 block = ivec2(gl_FragCoord.xy);
    for (int i = 0; i < side * side; i++)
        own[i] = textureGather(first, (corner + 2. * vec2(i % side, i / side)) / size);
    guess = vec2(0);
    if (part == 0.) {           // the smallest
        for (int i = 0; i < 289; i++)
            attempt(vec2(i % 17 - 8, i / 17 - 8));
        pixel = vec4(best, 0, 0);
        return;
    }
    guess = round(2. * vector(one, block / 2));
    for (int i = 0; i < 9; i++)
        attempt(round(2. * vector(one, block / 2 + ivec2(i % 3 - 1, i / 3 - 1))));
    attempt(vec2(0));
    if (part == 2.)
        attempt(round(vector(two, block)));
    vec2 middle = best;
    for (int i = 0; i < 9; i++)
        if (i != 4)
            attempt(middle + vec2(i % 3 - 1, i / 3 - 1));
    if (part == 2.)
        best += vec2(between(cost(best - vec2(1, 0)), cost(best + vec2(1, 0))), between(cost(best - vec2(0, 1)), cost(best + vec2(0, 1))));
    pixel = vec4(best, 0, 0);
}'''
# Which of the found movements passes through each block half way
CHOOSE = HEAD + b'''
const float moment = .5;
const int side = 4;
vec2 size = textureSize(first, 0), corner = floor(gl_FragCoord.xy) * 8. + 1., best;
float least = 1e9;

void attempt(vec2 v) {
    float sum = 0.;
    for (int i = 0; i < side * side; i++) {
        vec2 place = corner + 2. * vec2(i % side, i / side);
        sum += abs(texture(first, (place - moment * v) / size).r - texture(second, (place + (1. - moment) * v) / size).r);
    }
    if (sum < least) {
        least = sum;
        best = v;
    }
}

void main() {
    ivec2 block = ivec2(gl_FragCoord.xy);
    for (int i = 0; i < 9; i++) {
        ivec2 other = block + ivec2(i % 3 - 1, i / 3 - 1);
        attempt(vector(one, other));
        attempt(-vector(two, other));
    }
    pixel = vec4(best, 0, 0);
}'''
# Each point takes the movements of the four blocks around it, the more the better both pictures agree along it.
DRAW = HEAD + b'''
uniform float moment;

void main() {
    vec2 size = part == 1. ? vec2(textureSize(first, 0)) : 2. * vec2(textureSize(first, 0));
    vec2 place = at * size, grid = place / 8. - .5, share = fract(grid);
    vec4 sum = vec4(0);
    float all = 0.;
    for (int i = 0; i < 4; i++) {
        ivec2 corner = ivec2(i % 2, i / 2);
        vec2 v = vector(one, ivec2(floor(grid)) + corner), near = mix(1. - share, share, vec2(corner));
        vec4 a = texture(first, (place - moment * v) / size), b = texture(second, (place + (1. - moment) * v) / size);
        float apart = distance(a.rg, b.rg) * 25.;
        float weight = near.x * near.y * (exp(-apart * apart) + .001);
        sum += weight * mix(a, b, moment);
        all += weight;
    }
    pixel = sum / all;
}'''


class Between(filters.Chip):
    """New pictures between two NV12 pictures, along the movements in them"""
    LEVELS = 4

    def __init__(self, width, height):
        super().__init__()
        self.width, self.height = width, height
        self.sizes = [(width >> n, height >> n) for n in range(self.LEVELS)]
        self.grids = [((w + 7) // 8, (h + 7) // 8) for w, h in self.sizes]
        self.pair = [self.picture(), self.picture()]
        self.fields = [[self.vectors(*grid) for grid in self.grids] for _ in range(2)]      # there and back
        self.before = [self.vectors(*self.grids[0]) for _ in range(2)]
        self.chosen = self.vectors(*self.grids[0])
        self.out = self.texture(width, height, R8), self.texture(width // 2, height // 2, RG8)

    def picture(self):
        return [self.texture(*size, R8) for size in self.sizes], self.texture(self.width // 2, self.height // 2, RG8)

    def vectors(self, width, height):
        texture = self.texture(width, height, VECTORS)
        self.gl('FramebufferTexture2D', FRAMEBUFFER, 0x8ce0, TEXTURE, texture, 0)
        self.gl('Viewport', 0, 0, width, height)
        self.gl('Clear', 0x4000)
        return texture

    def paint(self, target, size, fragment, *sources, **settings):
        self.inputs = sources[:-1]
        self.draw(target, *size, fragment, sources[-1], **settings)

    def put(self, pixels):
        self.pair.reverse()
        luma, chroma = self.pair[1]
        address = ctypes.addressof((ctypes.c_char * len(pixels)).from_buffer(pixels))
        self.fill(luma[0], self.width, self.height, R8, address)
        self.fill(chroma, self.width // 2, self.height // 2, RG8, address + self.width * self.height)
        for level in range(1, self.LEVELS):
            self.paint(luma[level], self.sizes[level], HALF, luma[level - 1])

    def follow(self):
        for way, (one, two) in enumerate((self.pair, self.pair[::-1])):
            field = self.fields[way]
            field[0], self.before[way] = self.before[way], field[0]
            for level in reversed(range(self.LEVELS)):
                above = field[min(level + 1, self.LEVELS - 1)] if level < self.LEVELS - 1 else self.before[way]
                self.paint(field[level], self.grids[level], SEARCH, one[0][level], two[0][level], above, self.before[way],
                           part=0 if level == self.LEVELS - 1 else 2 if level == 0 else 1)
        # Good enough for all three moments between
        one, two = self.pair
        self.paint(self.chosen, self.grids[0], CHOOSE, one[0][0], two[0][0], self.fields[0][0], self.fields[1][0])

    def moment(self, moment, pixels):
        one, two = self.pair
        address = ctypes.addressof((ctypes.c_char * len(pixels)).from_buffer(pixels))
        for part, kind, a, b, size, offset in ((1, R8, one[0][0], two[0][0], self.sizes[0], 0),
                                               (2, RG8, one[1], two[1], self.sizes[1], self.width * self.height)):
            target = self.out[part - 1]
            self.paint(target, size, DRAW, a, b, self.chosen, part=part, moment=moment)
            self.gl('ReadPixels', 0, 0, *size, kind[1], BYTE, ctypes.c_void_p(address + offset))

    def __call__(self, pictures, steps):
        """Each picture but the last one, and the new ones after it: steps[n] pictures instead of picture n."""
        fresh = bytearray(self.width * self.height * 3 // 2)
        self.put(pictures[0])
        for picture, following, count in zip(pictures, pictures[1:], steps):
            yield picture
            self.put(following)
            self.follow()
            for n in range(1, count):
                self.moment(n / count, fresh)
                yield fresh


class Moment(camera_view.Direct):
    """For gst_run.run(): the viewfinder, and after press() the pictures of the clip. Then it sets 'stop'."""

    def __init__(self, show, stop):
        super().__init__(show)
        self.stop, self.pressed = stop, threading.Event()
        self.unused = [bytearray(SIZE) for _ in range(AROUND + SLOW + AROUND)]
        self.before, self.slow, self.after = deque(), [], []        # each: time in ns, picture
        self.count = self.next = 0

    def press(self, turn=0):
        """turn: of the phone now, not when the second after the moment is over"""
        self.turn = turn
        self.pressed.set()

    def attach(self, pipe):
        super().attach(pipe)

        def each(_pad, info, _):
            try:
                self.take(info.contents.data)
            except (OSError, RuntimeError, ValueError) as problem:
                print('Super Slow stopped:', problem)
                self.stop.set()
            return 1
        self.each = camera_view.PROBE(each)
        pad = self.view.pad(self.view.camera, b'src')
        self.view.probe(pad, 16, self.each, None, None)
        self.view.release(pad)

    def refresh(self):
        """The window does not need more than 60 a second."""
        time.sleep(max(0, self.next - time.monotonic()))
        self.next = time.monotonic() + 1 / 60
        super().refresh()

    def take(self, buffer):
        """Runs between the camera and everybody else, 4 ms are there for each picture."""
        if not self.count:
            os.sched_setaffinity(0, FAST)       # this thread
        turn, self.count = self.count % STEP == 0, self.count + 1
        if self.stop.is_set() or not turn and (not self.slow or self.after):
            return
        if not self.slow and not self.pressed.is_set():
            if len(self.before) == AROUND:
                self.unused.append(self.before.popleft()[1])
            pictures = self.before
        else:
            pictures = self.slow if len(self.slow) < SLOW else self.after
        pictures.append((ctypes.c_uint64.from_address(buffer + 72).value, self.copy(buffer)))      # GstBuffer.pts
        if len(self.after) == AROUND:
            self.stop.set()

    def copy(self, buffer):
        _, *places = self.view.places(buffer)
        if places != [WIDTH, ROWS, 0, WIDTH, WIDTH * ROWS, WIDTH]:
            raise ValueError('unexpected picture layout')
        picture = self.unused.pop()
        if self.view.extract(buffer, 0, ctypes.addressof(ctypes.c_char.from_buffer(picture)), SIZE) != SIZE:
            raise ValueError('short picture')
        return picture

    @property
    def complete(self):
        return len(self.slow) == SLOW and bool(self.after)


# --- Lamps -----------------------------------------------------------------------------------------------------------

BAND = 16


def solve(rows, values):
    """Least squares, with a hint of 'rather nothing' for what the times cannot tell apart"""
    size = len(rows[0])
    table = [[sum(r[i] * r[j] for r in rows) + (1e-3 * len(rows) if i == j else 0) for j in range(size)] +
             [sum(r[i] * v for r, v in zip(rows, values))] for i in range(size)]
    for i in range(size):
        for j in range(size):
            if j != i:
                share = table[j][i] / table[i][i]
                table[j] = [a - share * b for a, b in zip(table[j], table[i])]
    return [table[i][size] / table[i][i] for i in range(size)]


def even(pictures):
    """
    Lamps get brighter and darker 100 or 120 times a second, in every row at another time. Take out what follows that beat,
    if it is clearly more than the noise. Returns how many times more.
    """
    if len(pictures) < 12:
        return 0
    times = [(t - pictures[0][0]) / 1e9 for t, _ in pictures]
    span = times[-1]
    light = [[math.log(max(1, sum(memoryview(p)[row * WIDTH:(row + BAND) * WIDTH:7]) / (BAND * WIDTH / 7)))
              for _, p in pictures] for row in range(0, ROWS, BAND)]
    best = 0, None, None
    for beat in 100, 120:
        waves = [[f(2 * math.pi * beat * n * t) for n in (1, 2) for f in (math.sin, math.cos)] for t in times]
        rows = [[1, t / span, (t / span)**2, *wave] for t, wave in zip(times, waves)]
        found, beats, rest = [], 0, 0
        for values in light:
            middle = sum(values) / len(values)
            values = [v - middle for v in values]
            parts = solve(rows, values)
            found.append(parts[3:])
            for row, value in zip(rows, values):
                lamp = sum(a * b for a, b in zip(parts[3:], row[3:]))
                beats += lamp**2 / 4
                rest += (value - lamp - sum(a * b for a, b in zip(parts, row[:3])))**2 / (len(rows) - 7)
        clear = beats / (rest + 1e-12)
        if clear > best[0]:
            best = clear, waves, found
    clear, waves, found = best
    if clear < 3:           # noise alone gives 1
        return clear
    tables = {}
    for (_, picture), wave in zip(pictures, waves):
        for band, parts in enumerate(found):
            gain = round(512 * math.exp(-sum(a * b for a, b in zip(parts, wave))))
            if gain == 512:
                continue
            if gain not in tables:
                tables[gain] = (bytes(min(255, (v * gain + 256) >> 9) for v in range(256)),
                                bytes(min(255, max(0, 128 + ((v - 128) * gain + 256 >> 9))) for v in range(256)))
            for table, start, rows_ in zip(tables[gain], (band * BAND, ROWS + band * BAND // 2), (BAND, BAND // 2)):
                part = slice(start * WIDTH, (start + rows_) * WIDTH)
                picture[part] = picture[part].translate(table)
    return clear


# --- The clip --------------------------------------------------------------------------------------------------------

def steps(times):
    """How many pictures each one becomes. If the camera lost one, the gap gets more."""
    return [MORE * min(4, max(1, round((b - a) * FPS / 1e9))) for a, b in zip(times, times[1:])]


def save(moment, output, progress=lambda part: None, rotation=-90):
    """The clip of a Moment as an MP4. Takes about as long as the clip."""
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        clip = Path(folder) / 'clip.mp4'
        count = make(moment, clip, progress, rotation)
        clip.chmod(0o600)
        with clip.open('rb') as file:
            os.fsync(file.fileno())
        os.link(clip, output)
    return count


def make(moment, output, progress, rotation):
    if not moment.complete:
        raise ValueError('Stopped before the moment was over')
    before, slow, after = list(moment.before), moment.slow, moment.after
    for part in before, slow, after:
        even(part)
    slow = slow + after[:1]
    parts = steps([t for t, _ in slow])
    total = len(before) + sum(parts) + len(after)
    encoder = subprocess.Popen([
        'ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-y', '-noautorotate', '-display_rotation:v:0', str(rotation), '-f', 'rawvideo',
        '-pixel_format', 'nv12', '-video_size', f'{WIDTH}x{ROWS}', '-framerate', str(PLAYED), '-color_range', 'pc', '-i', 'pipe:0',
        '-vf', f'crop={WIDTH}:{HEIGHT}:0:0', '-c:v', 'libx264', '-preset', 'veryfast', '-bf', '0', '-g', str(PLAYED),
        '-b:v', f'{MEGABITS}M', '-maxrate', f'{MEGABITS}M', '-bufsize', f'{MEGABITS}M',
        '-color_range', 'pc', '-colorspace', 'smpte170m', '-color_trc', 'iec61966-2-1', '-color_primaries', 'bt709',
        '-movflags', '+faststart', *video_snap.location(), '-f', 'mp4', output], stdin=subprocess.PIPE)
    try:
        chip = Between(WIDTH, ROWS)
        done = 0
        for group in ((p for _, p in before), chip([p for _, p in slow], parts), (p for _, p in after)):
            for picture in group:
                encoder.stdin.write(picture)
                done += 1
                if done % 10 == 0:
                    progress(done / total)
        problem = chip.gl('GetError')
        chip.leave()
        encoder.stdin.close()
        if encoder.wait(60) or problem:
            raise OSError(f'the clip was not made ({encoder.returncode}, {problem:#x})')
    except BaseException:
        encoder.kill()
        encoder.wait()
        raise
    return total


def source(path):
    return (f'libcamerasrc name=camera camera-name="{path}" ! '
            f'video/x-raw,format=NV12,width={WIDTH},height={ROWS},framerate={FPS}/1 ! '
            'appsink name=view async=false sync=false enable-last-sample=false drop=true max-buffers=1 wait-on-eos=false')


def run(path, moment, limit=120):
    """The viewfinder until the clip's pictures are there or 'stop' is set"""
    import gst_run
    mine = {name: value for name, value in hfr.environment(FPS).items() if name.startswith('LIBCAMERA_CAMSS_')}
    kept = {name: os.environ.pop(name) for name in list(os.environ) if name.startswith('LIBCAMERA_CAMSS_')}
    os.environ.update(mine)
    try:
        gst_run.run(source(path), limit, on_frame=moment, stop=moment.stop)
    finally:
        for name in mine:
            os.environ.pop(name, None)
        os.environ.update(kept)
