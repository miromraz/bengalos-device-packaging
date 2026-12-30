# SPDX-License-Identifier: GPL-3.0-or-later
"""The phone's hardware JPEG encoder (V4L2, driver qcom-jenc): encode() one NV12 picture. OSError if there is none or it will not."""
import ctypes
from errno import EINVAL, EIO, ENODEV, ETIMEDOUT
import fcntl
import mmap
import os
from pathlib import Path
import select
import struct

PICTURE, JPEG = 10, 9                   # the two queues, both multi-planar
QUALITY = 0x009d0903


def number(n, size, way=3):
    return way << 30 | size << 16 | ord('V') << 8 | n


FORMAT, BUFFERS, QUERY, QUEUE, DEQUEUE = (number(n, size) for n, size in ((5, 208), (8, 20), (9, 88), (15, 88), (17, 88)))
START, CONTROL = number(18, 4, 1), number(28, 8)


def node():
    for name in Path('/sys/class/video4linux').glob('*/name'):
        if name.read_text() == 'qcom-jpeg-enc\n':
            return Path('/dev', name.parent.name)
    raise OSError(ENODEV, 'no JPEG encoder')


def buffer(kind, sizes=(0,)):
    """struct v4l2_buffer number 0 and its planes, with these numbers of bytes used."""
    planes = (ctypes.c_uint32 * (16 * len(sizes)))()
    for i, size in enumerate(sizes):
        planes[16 * i] = size
    data = bytearray(88)
    struct.pack_into('<II', data, 0, 0, kind)
    struct.pack_into('<I', data, 60, 1)
    struct.pack_into('<QI', data, 64, ctypes.addressof(planes), len(sizes))
    return data, planes


def encode(picture, w, h, quality=95):
    """The JPEG, 4:2:0, of the NV12 picture at the start of this open file, rows of w bytes."""
    fd, maps = os.open(node(), os.O_RDWR | os.O_NONBLOCK), {}
    try:
        for kind, code, sizes in (PICTURE, b'NM12', (w * h, w * h // 2)), (JPEG, b'JPEG', (0,)):
            data = bytearray(208)
            struct.pack_into('<I4x4I', data, 0, kind, w, h, *struct.unpack('<I', code), 1)
            data[188] = len(sizes)
            fcntl.ioctl(fd, FORMAT, data)
            if struct.unpack_from('<II4s', data, 8) != (w, h, code) or kind == PICTURE and struct.unpack_from('<I', data, 32)[0] != w:
                raise OSError(EINVAL, 'size')
        for kind, sizes in (PICTURE, (w * h, w * h // 2)), (JPEG, (0,)):
            fcntl.ioctl(fd, BUFFERS, bytearray(struct.pack('<5I', 1, kind, 1, 0, 0)))
            data, planes = buffer(kind, sizes)
            fcntl.ioctl(fd, QUERY, data)
            maps[kind] = [mmap.mmap(fd, planes[16 * i + 1], offset=planes[16 * i + 2]) for i in range(len(sizes))]
        fcntl.ioctl(fd, CONTROL, struct.pack('<Ii', QUALITY, quality))
        picture.seek(0)
        for plane, size in zip(maps[PICTURE], (w * h, w * h // 2)):
            if picture.readinto(memoryview(plane)[:size]) != size:
                raise OSError(EINVAL, 'short picture')
        for kind, sizes in (JPEG, (0,)), (PICTURE, (w * h, w * h // 2)):
            data, planes = buffer(kind, sizes)
            fcntl.ioctl(fd, QUEUE, data)
            fcntl.ioctl(fd, START, struct.pack('<i', kind))
        done = select.poll()
        done.register(fd, select.POLLIN)
        if not done.poll(2000):
            raise OSError(ETIMEDOUT, 'no JPEG')
        data, planes = buffer(JPEG)
        fcntl.ioctl(fd, DEQUEUE, data)
        size = planes[0]
        if struct.unpack_from('<I', data, 12)[0] & 0x40 or not size:       # V4L2_BUF_FLAG_ERROR
            raise OSError(EIO, 'JPEG failed')
        return maps[JPEG][0][:size]
    finally:
        os.close(fd)


if __name__ == '__main__':              # jpeg_encoder.py WIDTH HEIGHT PICTURE.nv12 OUT.jpg
    import sys
    import time
    with open(sys.argv[3], 'rb') as source:
        start = time.monotonic()
        jpeg = encode(source, int(sys.argv[1]), int(sys.argv[2]))
        print(len(jpeg), 'bytes, %.0f ms' % (1e3 * (time.monotonic() - start)))
    Path(sys.argv[4]).write_bytes(jpeg)
