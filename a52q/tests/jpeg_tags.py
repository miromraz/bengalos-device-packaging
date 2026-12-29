# SPDX-License-Identifier: GPL-3.0-or-later
"""Read the EXIF tags of an A52 JPEG without Pillow, which the phone does not have."""
import struct


def tags(path):
    with open(path, 'rb') as image:
        start = image.read(4)
        size, = struct.unpack('>H', image.read(2))
        app1 = image.read(size - 2)
    assert start == b'\xff\xd8\xff\xe1' and app1[:10] == b'Exif\0\0II*\0'
    tiff, found = app1[6:], {}
    todo = [struct.unpack_from('<I', tiff, 4)[0]]
    while todo:
        at = todo.pop()
        for i in range(struct.unpack_from('<H', tiff, at)[0]):
            entry = at + 2 + 12 * i
            tag, kind, count = struct.unpack_from('<HHI', tiff, entry)
            if kind == 3:
                found[tag], = struct.unpack_from('<H', tiff, entry + 8)
                continue
            value, = struct.unpack_from('<I', tiff, entry + 8)
            if tag == 34665:
                todo.append(value)
            elif kind == 2:
                where = value if count > 4 else entry + 8
                found[tag] = tiff[where:where + count - 1].decode('ascii')
            elif kind in (5, 10):
                found[tag] = struct.unpack_from('<II' if kind == 5 else '<ii', tiff, value)
            else:
                found[tag] = value
    return found
