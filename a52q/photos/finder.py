# SPDX-License-Identifier: GPL-3.0-or-later
"""The viewfinder in the window: the camera's own buffers, turned upright by the graphics chip, and the focus mark."""
import fcntl
import mmap
import os
import struct

import gi
gi.require_version('Gdk', '4.0')
gi.require_version('Gsk', '4.0')
from gi.repository import Gdk, GLib, GObject, Graphene, Gsk

from camera_view import HEAD

SYNC = 0x40086200       # DMA_BUF_IOCTL_SYNC


def camera_colours():
    """What the camera delivers: BT.601, full range"""
    colours = Gdk.CicpParams()
    colours.set_color_primaries(1)
    colours.set_transfer_function(13)
    colours.set_matrix_coefficients(6)
    colours.set_range(Gdk.CicpRange.FULL)
    return colours.build_color_state()


def picture(channel, data, fd, tables=None):
    """
    A texture of a picture that the camera lends. The graphics driver wants rows of a multiple of 64 bytes and the
    camera has 1440, so this copies once. The buffer goes back at once. tables: Pro's tone for brightness and colour.
    """
    number, width, height, *planes = HEAD.unpack(data)
    try:
        size = planes[2] + planes[3] * height // 2
        fcntl.ioctl(fd, SYNC, struct.pack('=Q', 1))         # start reading
        with mmap.mmap(fd, size, prot=mmap.PROT_READ) as pixels:
            copy = pixels[:]
        fcntl.ioctl(fd, SYNC, struct.pack('=Q', 5))         # end
    finally:
        os.close(fd)
        channel.send(b'\0' + number.to_bytes(4, 'little'))
    if tables:
        copy = copy[:planes[2]].translate(tables[0]) + copy[planes[2]:].translate(tables[1])
    make = Gdk.MemoryTextureBuilder()
    make.set_bytes(GLib.Bytes.new(copy))
    make.set_width(width)
    make.set_height(height)
    make.set_format(Gdk.MemoryFormat.G8_B8R8_420)
    make.set_color_state(camera_colours())
    for plane in (0, 1):
        make.set_offset(plane, planes[2 * plane])
        make.set_stride_for_plane(plane, planes[2 * plane + 1])
    return make.build()


class Finder(GObject.Object, Gdk.Paintable):
    """Upright picture, 3:4. Front is mirrored. 'spot' is the touched point, 0 to 1 from the top left."""

    def __init__(self, mirror=False):
        super().__init__()
        self.texture = self.spot = None
        self.mirror = mirror

    def show(self, texture):
        self.texture = texture
        self.invalidate_contents()

    def do_get_intrinsic_width(self):
        return 1080

    def do_get_intrinsic_height(self):
        return 1440

    def do_get_intrinsic_aspect_ratio(self):
        return .75

    def do_snapshot(self, snapshot, width, height):
        if not self.texture:
            return
        snapshot.save()
        if self.mirror:
            snapshot.translate(Graphene.Point().init(width, height))
            snapshot.rotate(90)
            snapshot.scale(-1, 1)
        else:
            snapshot.translate(Graphene.Point().init(width, 0))
            snapshot.rotate(90)
        snapshot.append_texture(self.texture, Graphene.Rect().init(0, 0, height, width))
        snapshot.restore()
        if self.spot:
            side = width / 8
            mark = Gsk.RoundedRect()
            mark.init_from_rect(Graphene.Rect().init(self.spot[0] * width - side / 2, self.spot[1] * height - side / 2,
                                                     side, side), side / 8)
            colour = Gdk.RGBA()
            colour.parse('#ffd54a')
            snapshot.append_border(mark, [2] * 4, [colour] * 4)
