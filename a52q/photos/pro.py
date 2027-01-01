# SPDX-License-Identifier: GPL-3.0-or-later
"""One 16 MP Main exposure. Device-specific conversion data stays on the phone."""
import ctypes
from dataclasses import dataclass
from fractions import Fraction
from functools import cached_property, lru_cache
from itertools import pairwise
import json
from pathlib import Path
import re

import white_balance

PROFILE = Path(__file__).with_name('pro.json')
# Samsung's steps in seconds. Its range on this phone is 1/6000 to 10 s.
SPEEDS = ('10', '8', '4', '2', '1', '0.5', '0.3', '1/4', '1/6', '1/8', '1/10', '1/15', '1/20', '1/30', '1/45', '1/50', '1/60', '1/90',
          '1/125', '1/180', '1/250', '1/350', '1/500', '1/750', '1/1000', '1/1500', '1/2000', '1/3000', '1/4000', '1/6000')
ISO = (50, 64, 80, 100, 125, 160, 200, 250, 320, 400, 500, 640, 800, 1600, 3200)
EV = tuple(i / 10 for i in range(-20, 21))
FOCUS = (None, *(i / 10 for i in range(101)))


TONE_FIELDS = ('contrast', 'highlights', 'shadows', 'saturation', 'tint')


@lru_cache(maxsize=1)
def _converters():
    # libyuv RAW means packed RGB, J420 is full-range planar YCbCr.
    lib = ctypes.CDLL('libyuv.so.0')
    converters = (lib.RAWToJ420, lib.J420ToRAW)
    for fn in converters:
        fn.argtypes = [ctypes.c_void_p, ctypes.c_int] * 4 + [ctypes.c_int] * 2
        fn.restype = ctypes.c_int
    return converters


def nv12(rgb, width, height):
    """A packed RGB picture as full-range NV12. OSError without libyuv"""
    luma, half = width * height, width // 2
    out, parts = bytearray(luma * 3 // 2), ctypes.create_string_buffer(luma * 3 // 2)
    at = [ctypes.addressof(parts) + n for n in (0, luma, luma * 5 // 4)]
    _converters()[0](rgb, 3 * width, at[0], width, at[1], half, at[2], half, width, height)
    planes = parts.raw
    out[:luma], out[luma::2], out[luma + 1::2] = planes[:luma], planes[luma:luma * 5 // 4], planes[luma * 5 // 4:]
    return bytes(out)


@dataclass(frozen=True)
class Tone:
    contrast: int = 0
    highlights: int = 0
    shadows: int = 0
    saturation: int = 0
    tint: int = 0

    def __post_init__(self):
        for key in TONE_FIELDS:
            level = getattr(self, key)
            if type(level) is not int or not -10 <= level <= 10:
                raise ValueError(f'Pro {key} must be an integer from -10 to 10')

    def options(self):
        return [arg for key in TONE_FIELDS if (value := getattr(self, key))
                for arg in ('--' + key, str(value))]

    @cached_property
    def tables(self):
        def clip(v):
            return min(255, max(0, round(v)))

        def luma(value):
            # Two independent half-range curves meet at mid-grey. Keep
            # black and white fixed and preserve ordering even at ±10.
            x = value / 127.5 - 1
            adjustment = self.shadows if x < 0 else self.highlights
            x += .09 * adjustment * abs(x) * (1 - abs(x))
            x += .045 * self.contrast * x * (1 - x * x)
            return clip(127.5 * (x + 1))

        # Moving both chroma channels together shifts green toward magenta.
        y = bytes(luma(v) for v in range(256))
        uv = bytes(clip(128 + (v - 128) * (1 + self.saturation / 10) + 2 * self.tint)
                   for v in range(256))
        return y, uv

    def apply_nv12(self, path, width, height):
        """Edit only the private full-range still before the first JPEG encode."""
        if width <= 0 or height <= 0 or width % 2 or height % 2:
            raise ValueError('Invalid Pro image dimensions')
        size = width * height
        with path.open('r+b') as image:
            if image.seek(0, 2) != size * 3 // 2:
                raise ValueError('Invalid Pro frame size')
            if self == Tone():
                return
            image.seek(0)
            for count, table in zip((size, size // 2), self.tables):
                while count:
                    length = min(count, 1 << 20)
                    block = image.read(length)
                    if len(block) != length:
                        raise ValueError('Incomplete Pro image')
                    image.seek(-length, 1)
                    image.write(block.translate(table))
                    count -= length

    def preview(self, pixels, width, height):
        if self == Tone():
            return pixels
        size = width * height
        if (width <= 0 or height <= 0 or width % 2 or height % 2 or size > 4096 * 4096
                or not isinstance(pixels, bytes) or len(pixels) != size * 3):
            raise ValueError('Invalid RGB preview')
        convert, restore = _converters()
        y = ctypes.create_string_buffer(size)
        u = ctypes.create_string_buffer(size // 4)
        v = ctypes.create_string_buffer(size // 4)
        stride = width // 2
        if convert(pixels, width * 3, y, width, u, stride, v, stride, width, height):
            raise ValueError('Cannot convert Pro preview')
        light, color = self.tables
        out = ctypes.create_string_buffer(size * 3)
        if restore(y.raw.translate(light), width, u.raw.translate(color), stride,
                   v.raw.translate(color), stride, out, width * 3, width, height):
            raise ValueError('Cannot display Pro preview')
        return out.raw


def profile():
    try:
        data = json.loads(PROFILE.read_text())
        gain, far, near = (data[key] for key in ('gain100', 'far', 'near'))
        distances, codes = zip(*data['lens']) if 'lens' in data else ((10, 11), (near, far))
        if (data['sensor'] != 's5kgw1p' or type(gain) not in (int, float)
                or not 2 <= gain <= 4 or type(far) != int or type(near) != int
                or not 0 <= far < near < 1024 or distances[0] != 10
                or any(a >= b for a, b in pairwise(distances)) or any(a <= b for a, b in pairwise((1024, *codes, -1)))):
            raise ValueError
        return gain, far, near
    except (OSError, KeyError, TypeError, ValueError):
        raise ValueError('Missing or invalid Main Pro profile') from None


def lens(focus):
    """The lens code for a distance in dioptres, from the profile's table of distances in cm as in Samsung's focus library.
    Infinity is its last row, the hyperfocal distance. Without a table even steps between the near and the far code."""
    _, far, near = profile()
    rows = json.loads(PROFILE.read_text()).get('lens')
    if not rows:
        return int(far + focus * (near - far) / 10 + .5)
    cm = min(100 / focus, rows[-1][0]) if focus else rows[-1][0]
    (a, x), (b, y) = next(pair for pair in pairwise(rows) if cm <= pair[1][0])
    return round(x + (cm - a) * (y - x) / (b - a))


def dial(focus):
    """The same place as a lens-position: even steps, 0 at the far code and 10 at the near one. Infinity can lie below 0, where libcamera stops at 0."""
    _, far, near = profile()
    return (lens(focus) - far) * 10 / (near - far)


def presets():
    try:
        return white_balance.steps(white_balance.read_profile()[1])
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        return []


@dataclass(frozen=True)
class AutoExposure:
    ev: float
    locked: bool = False        # as the metering had it when a touched place was locked

    def __post_init__(self):
        if self.ev not in EV:
            raise ValueError('Choose an EV from -2 to +2 in steps of 0.1')

    def options(self):
        return ['--ev', f'{self.ev:g}']

    def preview(self):
        return f'ae-enable=true exposure-value={self.ev:g} '

    def controls(self):
        return ['AeEnable: true', f'ExposureValue: {self.ev:g}']

    def confirm(self, metadata, log, shutter=None, iso=None):
        for name, held in (('ExposureTimeMode', shutter), ('AnalogueGainMode', iso)):
            if re.findall(rf'^[ \t]*{name} = (.*)$', metadata, re.M) != ['1' if held or self.locked else '0']:
                raise ValueError('Automatic exposure was not confirmed')
        if (log.count('Stock 3A daemon, pipeline delay ') != 1
                or 'using the built-in AE' in log
                or re.search(r'(?:Unsupported|Ignoring|Unknown).*ExposureValue', log, re.I)):
            raise ValueError('Automatic exposure did not use stock metering')


@dataclass(frozen=True)
class Shot:
    shutter: str | None
    iso: int | None
    focus: float | None = None
    kelvin: int | None = None
    ev: float | None = None
    locked: bool = False

    def __post_init__(self):
        if self.focus not in FOCUS:
            raise ValueError('Unsupported Pro focus')
        gain, far, _ = profile()
        if self.shutter not in (None, *SPEEDS) or self.iso not in (None, *ISO):
            raise ValueError('Unsupported Pro shutter or ISO')
        if self.shutter is self.iso is self.ev is None:
            raise ValueError('Choose a Pro shutter or ISO, or use --ev 0 for automatic exposure')
        # One of them can be set by hand, the metering sees to the other.
        auto = AutoExposure(self.ev or 0, self.locked) if self.shutter is None or self.iso is None else None
        if not auto and self.ev is not None:
            raise ValueError('EV requires automatic shutter or ISO')
        object.__setattr__(self, 'auto', auto)
        object.__setattr__(self, 'us', self.shutter and round(1_000_000 * Fraction(self.shutter)))
        object.__setattr__(self, 'gain', self.iso and gain * self.iso / 100)
        code = None if self.focus is None else lens(self.focus)
        object.__setattr__(self, 'code', code)
        point = None
        if self.kelvin is not None:
            point = next((p for p in presets() if p[0] == self.kelvin), None)
            if point is None:
                raise ValueError('Unavailable white balance preset')
        object.__setattr__(self, 'point', point)

    def options(self):
        args = self.auto.options() if self.auto else []
        if self.shutter:
            args.extend(['--shutter', self.shutter])
        if self.iso:
            args.extend(['--iso', str(self.iso)])
        if self.focus is not None:
            args.extend(['--focus', str(self.focus)])
        if self.point:
            args.extend(['--kelvin', str(self.kelvin)])
        return args

    def preview(self):
        props = self.auto.preview() if self.auto else 'ae-enable=false '
        if self.us:
            props += f'exposure-time-mode=manual exposure-time={self.us} '
        if self.gain:
            props += f'analogue-gain-mode=manual analogue-gain={self.gain:.6f} '
        if self.focus is not None:
            props += f'af-mode=manual lens-position={dial(self.focus):g} '
        return props + white_balance.camera_controls(self.point)

    def script(self):
        values = self.auto.controls() if self.auto else ['AeEnable: false']
        if self.us:
            values.extend(['ExposureTimeMode: 1', f'ExposureTime: {self.us}'])
        if self.gain:
            values.extend(['AnalogueGainMode: 1', f'AnalogueGain: {self.gain:.6f}'])
        if self.focus is not None:
            values.extend(['AfMode: 0', f'LensPosition: {dial(self.focus):g}'])
        if self.point:
            _, r, b = self.point
            values.extend(['AwbEnable: false', f'ColourGains: [ {r:.8f}, {b:.8f} ]'])
        return 'frames:\n  - 0:\n' + ''.join('      ' + x + '\n' for x in values)

    def confirm(self, exposure, metadata, log):
        def match(name, pattern):
            values = re.findall(rf'^[ \t]*{name} = (.*)$', metadata, re.M)
            if len(values) != 1 or not re.fullmatch(pattern, values[0]):
                raise ValueError(f'Unconfirmed Pro {name}')
            return values[0]

        if re.search(r'\bERROR\b|\bFATAL\b|Native RAW |Photo type |Failed to set the lens', log):
            raise ValueError('Pro capture failed or used a fallback')
        number = r'[0-9]+(?:\.[0-9]+)?'
        actual = float(match('AnalogueGain', number))
        digital = float(match('DigitalGain', number))
        if self.auto:
            self.auto.confirm(metadata, log, self.shutter, self.iso)
            # Samsung's metering keeps to times without flicker. In the dark its gain then ends up to 11 % above the ISO.
            if actual <= 0 or digital <= 0 or self.gain and not .95 < actual * digital / self.gain < 1.15:
                raise ValueError('Pro gain mismatch')
        else:
            match('ExposureTimeMode', '1')
            match('AnalogueGainMode', '1')
            # One gain code of rounding. The digital gain begins where the analogue one ends, above ISO 800.
            if abs(actual * digital - self.gain) > .03126 * digital or digital > 1 and self.gain < 31:
                raise ValueError('Pro sensor gain mismatch')
        # One sensor line of rounding. Stock's AEC counts with a clock that is .13 % faster than the sensor's here.
        if self.us and abs(exposure - self.us) > max(10, self.us * (0 if self.gain else .0015)):
            raise ValueError('Pro shutter speed mismatch')
        frames = re.findall(rf'ICP still: gain ({number}) lux {number} cct {number} '
                            rf'wb ({number}) 1 ({number})(?=\s|$)', log)
        # Auto uses the stock noise model's safe gain, which can differ from sensor gain.
        if (len(frames) != 1 or log.count('ICP still:') != 1 or float(frames[0][0]) <= 0
                or (not self.auto and abs(float(frames[0][0]) / actual / digital - 1) > .001)):
            raise ValueError('Pro processing gain mismatch')
        if self.point:
            match('AwbEnable', 'false')
            if any(abs(float(g) - p) > .001 for g, p in zip(frames[0][1:], self.point[1:])):
                raise ValueError('Pro white balance mismatch')
        # RAW holds the last successful PIX lens write. It has no LensPosition metadata.
        if self.code is not None:
            moves = re.findall(r'Lens to (\d+) in frame \d+', log)
            if not moves or int(moves[-1]) != max(self.code, profile()[1]):
                raise ValueError('Pro focus position not reached')
