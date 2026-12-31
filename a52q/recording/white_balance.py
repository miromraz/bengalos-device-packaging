"""Optional S5KGW1P reference points. Keep actual calibration on the phone."""
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile


BASE = Path('/usr/share/libcamera/ipa/camss/s5kgw1p.yaml')
PROFILE = Path.home() / '.config/a52-video/white-balance.json'


def read_profile(profile=PROFILE, base=BASE):
    data = json.loads(profile.read_text())
    text = base.read_bytes()
    if data['sensor'] != 's5kgw1p' or data['base_sha256'] != hashlib.sha256(text).hexdigest():
        raise ValueError('Camera profile does not match')
    points = data['points']
    if not isinstance(points, list) or not 2 <= len(points) <= 32:
        raise ValueError('Invalid white balance curve')
    last = 0
    for ct, r, b in points:
        if type(ct) is not int or not 1000 <= ct <= 15000 or ct <= last:
            raise ValueError('Invalid colour temperature')
        for gain in (r, b):
            if type(gain) not in (int, float) or not math.isfinite(gain) or not .25 <= gain <= 8:
                raise ValueError('Invalid colour gain')
        last = ct
    return text.decode(), points


def steps(points):
    """Every 100 K, as Samsung's slider has it. Between two points its inverse gains are straight lines."""
    found = []
    for (low, *a), (high, *b) in zip(points, points[1:]):
        for ct in range(-(-low // 100) * 100, high + (high == points[-1][0]), 100):
            part = (ct - low) / (high - low)
            found.append((ct, *(1 / ((1 - part) / x + part / y) for x, y in zip(a, b))))
    return found


def prepare(profile=PROFILE, base=BASE):
    """Populate only an empty AWB section, scoped to this process."""
    if os.environ.get('LIBCAMERA_IPA_CONFIG_PATH') or Path('/etc/libcamera/ipa/camss/s5kgw1p.yaml').exists():
        return None, []
    try:
        text, points = read_profile(profile, base)
        marker = '  - Awb:\n'
        if text.count(marker) != 1:
            return None, []
        lines = ['      colourGains:']
        for ct, r, b in points:
            lines.append(f'        - {{ ct: {ct}, gains: [ {r:.8f}, {b:.8f} ] }}')
        text = text.replace(marker, marker + '\n'.join(lines) + '\n')
        directory = tempfile.TemporaryDirectory(prefix='a52-video-ipa-',
                                                dir=os.environ.get('XDG_RUNTIME_DIR'))
        target = Path(directory.name) / 'camss'
        target.mkdir(mode=0o700)
        (target / base.name).write_text(text)
        os.environ['LIBCAMERA_IPA_CONFIG_PATH'] = directory.name
        return directory, points
    except (OSError, KeyError, ValueError, TypeError, OverflowError):
        return None, []


def camera_controls(point):
    if point is None:
        return ''
    _, r, b = point
    return f'awb-enable=false colour-gains="<(float){r:.8f},(float){b:.8f}>" '
