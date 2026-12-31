# SPDX-License-Identifier: GPL-3.0-or-later
"""QR codes in the viewfinder, found by zbar twice a second as in the stock camera app."""
import ctypes
import re
import threading
import time
from urllib.parse import urlsplit

EVERY = .5      # seconds
Y800 = int.from_bytes(b'Y800', 'little')


def library():
    try:
        zbar = ctypes.CDLL('libzbar.so.0')
    except OSError:
        return None
    for name in ('image_scanner_create', 'image_create', 'image_first_symbol', 'symbol_get_data'):
        getattr(zbar, 'zbar_' + name).restype = ctypes.c_void_p
    return zbar


def decode(zbar, pixels, width, height, start, row):
    """The text of a code in the brightness plane, or None"""
    scanner, image = ctypes.c_void_p(zbar.zbar_image_scanner_create()), ctypes.c_void_p(zbar.zbar_image_create())
    try:
        zbar.zbar_image_scanner_set_config(scanner, 0, 0, 0)        # no other kind of code
        zbar.zbar_image_scanner_set_config(scanner, 64, 0, 1)       # QR
        zbar.zbar_image_set_format(image, ctypes.c_ulong(Y800))
        zbar.zbar_image_set_size(image, row, height)
        zbar.zbar_image_set_crop(image, 0, 0, width, height)
        plane = pixels[start:start + row * height]
        zbar.zbar_image_set_data(image, plane, ctypes.c_ulong(len(plane)), None)
        if zbar.zbar_scan_image(scanner, image) < 1:
            return None
        symbol = ctypes.c_void_p(zbar.zbar_image_first_symbol(image))
        return ctypes.string_at(zbar.zbar_symbol_get_data(symbol)).decode(errors='replace') or None
    finally:
        zbar.zbar_image_destroy(image)
        zbar.zbar_image_scanner_destroy(scanner)


def meaning(text):
    """What to show, a web address to open or None, and what to copy"""
    try:
        link = urlsplit(text.strip())
        if link.scheme.lower() in ('http', 'https') and link.hostname:
            # The real host first, and in plain letters: what stands before an @ is only decoration.
            return link.hostname.encode('idna').decode() + link.path, text.strip(), text.strip()
    except ValueError:
        pass
    if text.upper().startswith('WIFI:'):
        fields = {key.upper(): re.sub(r'\\(.)', r'\1', value) for key, value in re.findall(r'(\w+):((?:\\.|[^;\\])*);', text[5:])}
        if fields.get('S'):
            return f'Wi-Fi {fields["S"]}', None, fields.get('P', '')
    return ' '.join(text.split()), None, text


class Reader:
    """look() gets every viewfinder picture. found(text) is called from another thread while 'wanted' is set."""
    wanted = busy = False
    last = 0

    def __init__(self, found):
        self.zbar, self.found = library(), found

    def look(self, pixels, width, height, planes):
        if self.wanted and self.zbar and not self.busy and time.monotonic() - self.last >= EVERY:
            self.busy, self.last = True, time.monotonic()
            threading.Thread(target=self.read, args=(pixels, width, height, *planes[:2]), daemon=True).start()

    def read(self, *picture):
        try:
            text = decode(self.zbar, *picture)
            if text and self.wanted:
                self.found(text)
        finally:
            self.busy = False
