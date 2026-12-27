#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
import ctypes as c
from pathlib import Path
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'photos'))
import panorama as p

scene = c.CDLL(str(Path.cwd() / 'scene.so')).scene
scene.argtypes = [c.c_void_p] + [c.c_int]*6
scene.restype = None


def image(x, y, b=0, w=p.W, h=p.H, project=True):
    data = c.create_string_buffer(w*h*3)
    scene(data, x, y, b, w, h, int(project))
    return data.raw


if __name__ == '__main__':
    zero = image(0,0)
    assert len(p.preview(zero)) == 288*512*3
    for direction in (1, -1):
        sweep = p.Sweep()
        sweep.observe(zero)
        sweep.observe(zero)
        sweep.observe(image(132, 0))
        sweep.observe(image(420, 99))
        sweep.observe(image(0, 0, 12))
        sweep.observe(bytes(len(zero)))
        assert len(sweep.frames) == 1
        for n in range(1, 5):
            sweep.observe(image(direction*n*387, n*13))
            assert len(sweep.frames) == n+1, (n, sweep.hint)
            x, y = sweep.frames[-1][:2]
            assert abs(x-direction*n*387) <= n and abs(y-n*13) <= n, (x, y)
            sweep.observe(image(direction*(n-1)*387, (n-1)*13))
            assert len(sweep.frames) == n+1
        result = sweep.render()
        w,h = result.get_width(),result.get_height()
        expected = image(-1548 if direction < 0 else 0,52,0,w,h,False)
        rgb = result.get_pixels()
        assert len(rgb) == len(expected)
        errors = [abs(a-b) for a,b in zip(rgb[::231],expected[::231])]
        mae = sum(errors)/len(errors)
        print('sweep',direction,w,h,'mean absolute error',round(mae,2), flush=True)
        assert mae < 4 and max(errors) < 32
        assert min(rgb) > 0
        with tempfile.TemporaryDirectory() as tmp:
            out = sweep.save(Path(tmp))
            assert out.stat().st_mode & 0o777 == 0o600
            saved = p.GdkPixbuf.Pixbuf.new_from_file(str(out))
            assert (saved.get_width(),saved.get_height()) == (w,h)
            try:
                p.publish(Path(tmp), b'bad', out.name)
                raise AssertionError('overwrote a file')
            except FileExistsError:
                assert len(list(Path(tmp).iterdir())) == 1
    sweep = p.Sweep()
    sweep.observe(zero)
    sweep.observe(image(367,-6,9))
    assert len(sweep.frames) == 2
    for faulty in [b'', zero[:-1], zero+b'x']:
        try:
            sweep.observe(faulty)
            raise AssertionError('accepted invalid input')
        except ValueError:
            pass
    for sample in [bytes(len(zero)), (bytes([55]*48+[198]*48)*((len(zero)+95)//96))[:len(zero)]]:
        sweep = p.Sweep()
        sweep.observe(sample)
        sweep.observe(sample)
        assert len(sweep.frames) <= 1
        try:
            sweep.render()
            raise AssertionError('saved a single image')
        except ValueError:
            pass
    print('PASS panorama geometry, matching, direction, exposure, JPEG and refusal')
