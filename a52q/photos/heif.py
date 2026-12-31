"""High efficiency pictures (HEIF): the chip's video encoder compresses the photo in squares, as on the stock camera."""
from pathlib import Path
import re
import struct
import subprocess

SIDE = 512
# The encoder's fixed quality step. 16 comes out as close to the picture as our JPEG with 95, in half the size.
STEP = 16
ENCODER = ('v4l2h265enc', 'extra-controls=encode,video_bitrate_mode=2,frame_level_rate_control_enable=0,video_gop_size=1,'
           f'hevc_i_frame_qp_value={STEP},hevc_minimum_qp_value={STEP},hevc_maximum_qp_value={STEP}')


def squares(picture, w, h):
    """An NV12 picture cut into NV12 squares, row by row. The last ones repeat the edge."""
    picture = memoryview(picture)
    planes = (picture[:w * h], h, SIDE, 1), (picture[w * h:w * h * 3 // 2], h // 2, SIDE // 2, 2)
    for top in range(0, h, SIDE):
        for left in range(0, w, SIDE):
            for plane, high, tall, step in planes:
                first = top * tall // SIDE
                for y in range(first, first + tall):
                    row = min(y, high - 1) * w
                    piece = plane[row + left:row + min(left + SIDE, w)]
                    yield piece
                    if len(piece) < SIDE:
                        yield bytes(piece[-step:]) * ((SIDE - len(piece)) // step)


def compress(picture, w, h, folder):
    """The squares as HEVC pictures, each on its own, in one stream"""
    with (folder / 'squares').open('wb') as out:
        out.writelines(squares(picture, w, h))
    subprocess.run(['/usr/bin/gst-launch-1.0', '-q', 'filesrc', 'location=squares', f'blocksize={SIDE * SIDE * 3 // 2}', '!',
                    'rawvideoparse', 'format=nv12', f'width={SIDE}', f'height={SIDE}', 'framerate=30/1', '!', *ENCODER, '!', 'h265parse', '!',
                    'video/x-h265,stream-format=byte-stream,alignment=au', '!', 'filesink', 'location=stream'],
                   cwd=folder, timeout=25, check=True, stdout=subprocess.DEVNULL)
    return (folder / 'stream').read_bytes()


def box(kind, *parts):
    data = b''.join(parts)
    return struct.pack('>I4s', len(data) + 8, kind) + data


def setup(sets):
    """The decoder's configuration record from the parameter sets by type: 32 video, 33 sequence, 34 picture"""
    # After the header and one byte come profile and level. 0 0 3 stands for 0 0.
    general = sets[33].replace(b'\0\0\3', b'\0\0')[3:15]
    return box(b'hvcC', b'\1', general, b'\xf0\0\xfc\xfd\xf8\xf8\0\0\x0f\3',
               *(struct.pack('>BHH', 0x80 | kind, 1, len(sets[kind])) + sets[kind] for kind in (32, 33, 34)))


def container(stream, w, h, tiff, orientation):
    """A HEIC file with the squares of this stream as a grid"""
    sets, tiles = {}, []
    for unit in re.split(b'\0\0\1', stream)[1:]:
        unit = unit.rstrip(b'\0')
        kind = unit[0] >> 1 & 63
        if kind in (32, 33, 34):
            if sets.setdefault(kind, unit) != unit:
                raise ValueError('the encoder changed its settings')
        elif 16 <= kind <= 21:
            if unit[2] & 0x80:          # the first slice of a picture
                tiles.append(b'')
            tiles[-1] += struct.pack('>I', len(unit)) + unit
    across, down = -(-w // SIDE), -(-h // SIDE)
    if len(tiles) != across * down or len(sets) != 3:
        raise ValueError(f'{len(tiles)} of {across * down} squares')
    grid, exif = len(tiles) + 1, len(tiles) + 2
    items = [*tiles, struct.pack('>4B2H', 0, 0, down - 1, across - 1, w, h), b'\0\0\0\0' + tiff]
    kinds = [b'hvc1'] * len(tiles) + [b'grid', b'Exif']
    turn = {1: 0, 8: 1, 3: 2, 6: 3}[orientation]        # quarters to the left
    properties = box(b'ipco', setup(sets), box(b'ispe', struct.pack('>3I', 0, SIDE, SIDE)), box(b'ispe', struct.pack('>3I', 0, w, h)),
                     # sRGB with JPEG's matrix and range
                     box(b'colr', b'nclx', struct.pack('>3HB', 1, 13, 6, 0x80)), box(b'pixi', b'\0\0\0\0\3\x08\x08\x08'), box(b'irot', bytes([turn])))
    uses = [struct.pack('>H5B', i + 1, 4, 0x81, 2, 4, 5) for i in range(len(tiles))] + [struct.pack('>H5B', grid, 4, 3, 4, 5, 0x86)]

    def head(start):
        places = b''
        for i, item in enumerate(items):
            places += struct.pack('>3H2I', i + 1, 0, 1, start, len(item))
            start += len(item)
        return box(b'meta', b'\0\0\0\0', box(b'hdlr', b'\0' * 8 + b'pict' + b'\0' * 13), box(b'pitm', struct.pack('>IH', 0, grid)),
                   box(b'iloc', struct.pack('>IBBH', 0, 0x44, 0, len(items)), places),
                   box(b'iinf', struct.pack('>IH', 0, len(items)),
                       *(box(b'infe', struct.pack('>I2H4sB', 2 << 24 | (kind != b'grid'), i + 1, 0, kind, 0)) for i, kind in enumerate(kinds))),
                   box(b'iref', b'\0\0\0\0', box(b'dimg', struct.pack(f'>2H{len(tiles)}H', grid, len(tiles), *range(1, grid))),
                       box(b'cdsc', struct.pack('>3H', exif, 1, grid))),
                   box(b'iprp', properties, box(b'ipma', struct.pack('>2I', 0, len(uses)), *uses)))
    brand = box(b'ftyp', b'heic\0\0\0\0mif1heic')
    size = len(brand) + len(head(0)) + 8
    return brand + head(size) + box(b'mdat', *items)


def encode(picture, w, h, tiff, orientation, folder):
    return container(compress(picture, w, h, Path(folder)), w, h, tiff, orientation)
