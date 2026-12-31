"""Profile validation with synthetic gains, no camera or device data."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'recording'))
import white_balance as wb

with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'XDG_RUNTIME_DIR': tmp}):
    os.environ.pop('LIBCAMERA_IPA_CONFIG_PATH', None)
    root = Path(tmp)
    base, profile = root / 's5kgw1p.yaml', root / 'profile'
    base.write_text('algorithms:\n  - Awb:\n  - Ccm:\n')
    digest = hashlib.sha256(base.read_bytes()).hexdigest()
    valid = [[3000, 1, 2], [6000, 2, 1]]
    for points in ([], [valid[0]], valid[::-1], valid * 2, [[3000, .1, 1], valid[1]],
                   [[3000, 1, float('nan')], valid[1]], [[3000, 'bad', 2], valid[1]]):
        profile.write_text(json.dumps(dict(sensor='s5kgw1p', base_sha256=digest, points=points)))
        assert wb.prepare(profile, base) == (None, [])
    data = dict(sensor='s5kgw1p', base_sha256=digest, points=valid)
    for key in ('sensor', 'base_sha256'):
        profile.write_text(json.dumps({**data, key: 'other'}))
        assert wb.prepare(profile, base) == (None, [])
    profile.write_text(json.dumps(data))
    directory, points = wb.prepare(profile, base)
    assert points == valid
    assert (Path(directory.name) / 'camss' / base.name).read_text().count('gains:') == 2
    assert wb.prepare(profile, base) == (None, [])
    steps = wb.steps([[2300, 1, 2], [2850, 2, 2], [4000, 2, 1]])
    assert [p[0] for p in steps] == list(range(2300, 4001, 100)) and steps[0] == (2300, 1, 2) and steps[-1] == (4000, 2, 1)
    assert abs(steps[1][1] - 1.1) < 1e-9 and steps[1][2] == 2 and wb.steps([]) == []
    assert wb.camera_controls(None) == ''
    assert 'awb-enable=false' in wb.camera_controls(points[0])
    directory.cleanup()
print('PASS profile matching, gain limits, existing override and Auto')
