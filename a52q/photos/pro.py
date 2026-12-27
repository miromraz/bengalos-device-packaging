# SPDX-License-Identifier: GPL-3.0-or-later
"""One 16 MP Main exposure. Device-specific conversion data stays on the phone."""
import ctypes
from dataclasses import dataclass
from functools import cached_property, lru_cache
import json
from pathlib import Path
import re

import white_balance

PROFILE = Path(__file__).with_name('pro.json')
SPEEDS = (40, 50, 60, 100, 125, 250, 500, 1000, 2000, 4000)
ISO = (50, 100, 200, 400, 800)
EV = tuple(i / 2 for i in range(-4, 5))
FOCUS = (None, 0, 0.5, 1, 2, 4, 6, 8, 10)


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
        if (data['sensor'] != 's5kgw1p' or type(gain) not in (int, float)
                or not 2 <= gain <= 4 or type(far) != int or type(near) != int
                or not 0 <= far < near < 1024):
            raise ValueError
        return gain, far, near
    except (OSError, KeyError, TypeError, ValueError):
        raise ValueError('Missing or invalid Main Pro profile') from None


def presets():
    try:
        return white_balance.read_profile()[1]
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        return []


@dataclass(frozen=True)
class AutoExposure:
    ev: float

    def __post_init__(self):
        if self.ev not in EV:
            raise ValueError('Choose an EV from -2 to +2 in half stops')

    def options(self):
        return ['--ev', f'{self.ev:g}']

    def preview(self):
        return f'ae-enable=true exposure-value={self.ev:g} '

    def controls(self):
        return ['AeEnable: true', f'ExposureValue: {self.ev:g}']

    def confirm(self, metadata, log):
        for name in ('ExposureTimeMode', 'AnalogueGainMode'):
            if re.findall(rf'^[ \t]*{name} = (.*)$', metadata, re.M) != ['0']:
                raise ValueError('Automatic exposure was not confirmed')
        if (log.count('Stock 3A daemon, pipeline delay ') != 1
                or 'using the built-in AE' in log or '3A converged after ' not in log
                or re.search(r'(?:Unsupported|Ignoring|Unknown).*ExposureValue', log, re.I)):
            raise ValueError('Automatic exposure did not settle with stock metering')


@dataclass(frozen=True)
class Shot:
    shutter: int | None
    iso: int | None
    focus: float | None = None
    kelvin: int | None = None
    ev: float | None = None

    def __post_init__(self):
        if self.focus not in FOCUS:
            raise ValueError('Unsupported Pro focus')
        gain, far, near = profile()
        auto = AutoExposure(self.ev) if self.ev is not None else None
        object.__setattr__(self, 'auto', auto)
        if auto:
            if self.shutter is not None or self.iso is not None:
                raise ValueError('EV requires automatic shutter and ISO')
        else:
            if self.shutter not in SPEEDS or self.iso not in ISO:
                raise ValueError('Choose Pro shutter and ISO together or use --ev 0 for automatic exposure')
            object.__setattr__(self, 'us', round(1_000_000 / self.shutter))
            object.__setattr__(self, 'gain', gain * self.iso / 100)
        code = None if self.focus is None else int(far + self.focus * (near - far) / 10 + .5)
        object.__setattr__(self, 'code', code)
        point = None
        if self.kelvin is not None:
            point = next((p for p in presets() if p[0] == self.kelvin), None)
            if point is None:
                raise ValueError('Unavailable white balance preset')
        object.__setattr__(self, 'point', point)

    def options(self):
        args = self.auto.options() if self.auto else [
            '--shutter', str(self.shutter), '--iso', str(self.iso)]
        if self.focus is not None:
            args.extend(['--focus', str(self.focus)])
        if self.point:
            args.extend(['--kelvin', str(self.kelvin)])
        return args

    def preview(self):
        props = self.auto.preview() if self.auto else (
            f'ae-enable=false exposure-time={self.us} analogue-gain={self.gain:.6f} ')
        if self.focus is not None:
            props += f'af-mode=manual lens-position={self.focus:g} '
        return props + white_balance.camera_controls(self.point)

    def script(self):
        values = self.auto.controls() if self.auto else [
            'AeEnable: false', f'ExposureTime: {self.us}', f'AnalogueGain: {self.gain:.6f}']
        if self.focus is not None:
            values.extend(['AfMode: 0', f'LensPosition: {self.focus:g}'])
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
            self.auto.confirm(metadata, log)
            if actual <= 0 or digital <= 0:
                raise ValueError('Invalid automatic gain')
        else:
            match('ExposureTimeMode', '1')
            match('AnalogueGainMode', '1')
            # One sensor line and one gain code of rounding, no digital boost.
            if abs(exposure - self.us) > 10:
                raise ValueError('Pro shutter speed mismatch')
            if abs(actual - self.gain) > .03126 or digital != 1:
                raise ValueError('Pro sensor gain mismatch')
        frames = re.findall(rf'ICP still: gain ({number}) lux {number} cct {number} '
                            rf'wb ({number}) 1 ({number})(?=\s|$)', log)
        # Auto uses the stock noise model's safe gain, which can differ from sensor gain.
        if (len(frames) != 1 or log.count('ICP still:') != 1 or float(frames[0][0]) <= 0
                or (not self.auto and abs(float(frames[0][0]) - actual) > .001)):
            raise ValueError('Pro processing gain mismatch')
        if self.point:
            match('AwbEnable', 'false')
            if any(abs(float(g) - p) > .001 for g, p in zip(frames[0][1:], self.point[1:])):
                raise ValueError('Pro white balance mismatch')
        # RAW holds the last successful PIX lens write. It has no LensPosition metadata.
        if self.code is not None:
            moves = re.findall(r'Lens to (\d+) in frame \d+', log)
            if not moves or int(moves[-1]) != self.code:
                raise ValueError('Pro focus position not reached')
