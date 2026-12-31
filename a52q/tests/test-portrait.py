#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Portrait without a camera: the mark in the preview, the plain photo on any error, and what the blur helper is given."""
import os
from pathlib import Path
import struct
import sys
import tempfile
import time
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'photos'))
import portrait

W, H = 360, 480
for spot in ((.5, .5), (0, 0), (.999, .999)):
    picture = portrait.mark(bytes(W * H * 3), W, H, spot)
    assert len(picture) == W * H * 3 and set(picture) == {0, 255}
    rows = [y for y in range(H) if any(picture[y * W * 3:(y + 1) * W * 3])]
    assert len(rows) == 45 and rows[-1] - rows[0] == 44
    side = picture[rows[20] * W * 3:(rows[20] + 1) * W * 3]
    assert side.count(255) == 12 and side.rindex(255) - side.index(255) == 45 * 3 - 1

s = portrait.Portrait(None)
portrait.photo_session.Session.publish = lambda *_: None
for text, faces, middle in (('', 0, (.5, .5)), ('FaceDetectFaceRectangles = [  ]\n', 0, (.5, .5)),
                            ('Lux = 9\nFaceDetectFaceRectangles = [ (10, 20)/100x100, (2000, 867)/624x867 ]\n', 2, (.5, .375)),
                            ('FaceDetectFaceRectangles = [ (-400, -90)/500x100 ]\n', 1, (0, 0))):
    s.publish(None, SimpleNamespace(stdout=text), None)
    assert s.details['faces'] == faces and max(abs(a - b) for a, b in zip(s.face, middle)) < .001, (text, s.face)

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    helper = tmp / 'bwrap'
    helper.write_text('#!/bin/sh\necho "$@" >"$0.args"; test -e "$0.fail" && exit 1; exit 0\n')
    helper.chmod(0o700)
    os.environ['PATH'] = f'{tmp}:' + os.environ['PATH']
    photo = tmp / 'still.bin'
    photo.write_bytes(b'photo')
    s = portrait.Portrait(None)
    s.details['first'] = 5_000_000_000
    s.apply_nv12(photo, 4624, 3468)
    assert s.plain and not s.settled()                  # no depth camera yet
    s.problem = OSError('busy')
    assert s.settled()                                  # none at all: the shutter still works
    s.depth = SimpleNamespace(nearest=lambda first: (first + gap, 1, 1, b'raw'), stride=3232)
    for gap, fail, plain in ((.2, False, True), (.01, True, True), (.01, False, False)):
        (tmp / 'bwrap.fail').touch() if fail else (tmp / 'bwrap.fail').unlink(missing_ok=True)
        s.level, s.spot, s.face = 7, (1, .25), (.5, .5)
        s.apply_nv12(photo, 4624, 3468)
        assert s.plain == plain and photo.read_bytes() == b'photo'
    assert (tmp / 'bwrap.args').read_text().split()[-4:] == ['3232', '7', '4623', '867']
    s = portrait.Front(None)
    assert s.settled()
    for fail in (True, False):
        (tmp / 'bwrap.fail').touch() if fail else (tmp / 'bwrap.fail').unlink()
        s.level = 3
        s.apply_nv12(photo, 3264, 2448)
        assert s.plain == fail and photo.read_bytes() == b'photo'
    assert (tmp / 'bwrap.args').read_text().split()[-4:] == ['3264', '2448', '3', '0']
    # Beauty: on Front before the blur, on Main after it, as on stock
    main, seen = portrait.Portrait(None), []
    main.details['first'] = 5_000_000_000
    main.depth, main.face = SimpleNamespace(nearest=lambda first: (first, 1, 1, b'raw'), stride=3232), (.5, .5)
    for one in (s, main):
        (tmp / 'bwrap.args').unlink()
        one.iso, one.tone = 800, SimpleNamespace(apply_nv12=lambda *_: seen.append((tmp / 'bwrap.args').exists()))
        one.apply_nv12(photo, 4624, 3468)
        assert one.tone.iso == 800 and not one.plain
    assert seen == [False, True]
    # The live preview: a filter that answers twice and then ends, then one that is not there at all.
    size = W * H * 3
    helper.write_text(f"""#!{sys.executable}
import sys
for _ in range(2):
    level, *_ = sys.stdin.buffer.read(1 + {size})
    sys.stdout.buffer.write(bytes([level]) * {size})
    sys.stdout.buffer.flush()
""")
    live = portrait.Live(tmp, '/h/x', 1)
    assert [live(bytes((level,)), bytes(size)) for level in (7, 0, 5, 5)] == [b'\7' * size] + [bytes(size)] * 3
    assert live.off and live.process.poll() is not None
    live.close()
    helper.unlink()
    os.environ['PATH'] = str(tmp)
    assert portrait.Live(tmp, '/h/x')(b'5', b'as it was') == b'as it was'

# The rear preview: the depth picture from the same moment, the touched point, and no blur without fresh depth pictures.
s = portrait.Portrait(None)
assert s.show(b'plain') == b'plain'
with tempfile.TemporaryFile() as s.rows:
    s.live = lambda head, pixels: (struct.unpack('<3H', head), pixels, os.pread(s.rows.fileno(), 9, 0))
    now = time.monotonic() - s.LATE
    s.depth = SimpleNamespace(error=None, stride=3232, recent=[(now + t, name) for t, name in ((-.09, b'old'), (.01, b'now'), (.08, b'new'))])
    assert s.show(b'p') == ((240, 180, portrait.LEVEL), b'p', b'now')
    s.spot, s.level = (1, .25), 7
    assert s.show(b'p') == ((479, 90, 7), b'p', b'now')
    s.depth.recent = [(now - 1, b'old')]
    assert s.show(b'p') == b'p'
    s.depth = SimpleNamespace(error=OSError('gone'), recent=[(now, b'now')])
    assert s.show(b'p') == b'p'
print('PASS portrait')
