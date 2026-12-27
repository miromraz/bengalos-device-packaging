# SPDX-License-Identifier: GPL-3.0-or-later
"""One 16 MP Main exposure. Device-specific conversion data stays on the phone."""
from dataclasses import dataclass
import json
from pathlib import Path
import re

import white_balance

PROFILE = Path(__file__).with_name('pro.json')
SPEEDS = (40, 50, 60, 100, 125, 250, 500, 1000, 2000, 4000)
ISO = (50, 100, 200, 400, 800)
EV = tuple(i / 2 for i in range(-4, 5))
FOCUS = (None, 0, 0.5, 1, 2, 4, 6, 8, 10)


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
