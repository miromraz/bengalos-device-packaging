# SPDX-License-Identifier: GPL-3.0-or-later
"""QR codes in the viewfinder, found by zbar twice a second as in the stock camera app."""
import ctypes
import re
import subprocess
import threading
import time
from urllib.parse import quote, unquote, urlsplit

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


def decode(zbar, pixels, width, height, start, row, size=None):
    """The text of a code in the brightness plane, or None. size: only look at so much in the middle"""
    w, h = size or (width, height)
    scanner, image = ctypes.c_void_p(zbar.zbar_image_scanner_create()), ctypes.c_void_p(zbar.zbar_image_create())
    try:
        zbar.zbar_image_scanner_set_config(scanner, 0, 0, 0)        # no other kind of code
        zbar.zbar_image_scanner_set_config(scanner, 64, 0, 1)       # QR
        zbar.zbar_image_set_format(image, ctypes.c_ulong(Y800))
        zbar.zbar_image_set_size(image, row, height)
        zbar.zbar_image_set_crop(image, (width - w) // 2, (height - h) // 2, w, h)
        plane = pixels[start:start + row * height]
        zbar.zbar_image_set_data(image, plane, ctypes.c_ulong(len(plane)), None)
        if zbar.zbar_scan_image(scanner, image) < 1:
            return None
        symbol = ctypes.c_void_p(zbar.zbar_image_first_symbol(image))
        return ctypes.string_at(zbar.zbar_symbol_get_data(symbol)).decode(errors='replace') or None
    finally:
        zbar.zbar_image_destroy(image)
        zbar.zbar_image_scanner_destroy(scanner)


def in_picture(path):
    """The text of a code in a saved picture, or None"""
    zbar = library()
    for side in (1600, 3200) if zbar else ():       # a small code in a large photo needs the second
        fit = f'scale={side}:{side}:force_original_aspect_ratio=decrease,pad={side}:{side}'
        pixels = subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-i', path, '-frames:v', '1', '-vf', fit, '-pix_fmt', 'gray', '-f', 'rawvideo', '-'],
                                stdout=subprocess.PIPE, check=True, timeout=20).stdout
        text = decode(zbar, pixels, side, side, 0, side)
        if text:
            return text


# What the button says by the kind of link, as in Samsung's app
ACTS = dict(http='Open', https='Open', tel='Call', sms='Message', mailto='Email', geo='Map', wifi='Connect', begin='Add')


def fields(text):
    """KEY:value; pairs, with a backslash before what belongs to a value"""
    return {key.upper(): re.sub(r'\\(.)', r'\1', value) for key, value in re.findall(r'(\w+):((?:\\.|[^;\\])*);', text + ';')}


def lines(text):
    """The first value of each property of a vCard or an event"""
    found = {}
    for key, value in re.findall(r'^([\w-]+)[^:\n]*:(.*)$', re.sub(r'\r?\n[ \t]', '', text).replace('\r', ''), re.M):
        found.setdefault(key.upper(), re.sub(r'\\([,;\\])', r'\1', value).strip())
    return found


def number(text):
    """For a call. Codes with * and # can change the settings of the phone contract: those are only shown."""
    return re.sub(r'[^+\d]', '', text) if re.fullmatch(r'\+?[\d\s().-]{2,25}', text.strip()) else None


def person(name, call, mail):
    name = ' '.join(reversed(name.split(',', 1))).strip()
    title = f'{name} ({call or mail})' if name and (call or mail) else name or call or mail
    return title, f'tel:{number(call)}' if number(call) else f'mailto:{quote(mail, safe="@")}' if mail else None, call or mail or name


def other(text):
    """Like meaning(), for everything but web addresses. None: plain text"""
    kind, _, rest = text.strip().partition(':')
    kind = kind.lower()
    if kind == 'tel' and number(rest):
        return rest, f'tel:{number(rest)}', rest
    if kind in ('sms', 'smsto', 'mms', 'mmsto'):
        to, query, body = re.fullmatch(r'([^?:]*)(\?body=|[?:]|$)(.*)', rest, re.S | re.I).groups()
        body = unquote(body) if '?' in query else body
        if number(to):
            return f'{to} {" ".join(body.split())}'.strip(), f'sms:{number(to)}' + f'?body={quote(body, safe="")}' * bool(body), body or to
    if kind == 'mailto' and '@' in rest:
        return unquote(rest.partition('?')[0]), 'mailto:' + rest, unquote(rest.partition('?')[0])
    if kind == 'matmsg' and (mail := fields(rest)).get('TO'):
        more = '&'.join(f'{name}={quote(mail[key], safe="")}' for name, key in (('subject', 'SUB'), ('body', 'BODY')) if mail.get(key))
        return mail['TO'], f'mailto:{quote(mail["TO"], safe="@")}' + f'?{more}' * bool(more), mail['TO']
    if kind == 'geo' and (place := re.match(r'(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)(?![\d.])', rest)):
        return ', '.join(place.groups()), 'geo:' + ','.join(place.groups()), ','.join(place.groups())
    if kind == 'wifi' and (net := fields(rest)).get('S'):
        return f'Wi-Fi {net["S"]}', 'WIFI:' + rest, net.get('P', '')
    if kind == 'mecard' and (card := fields(rest)):
        return person(card.get('N', ''), card.get('TEL', ''), card.get('EMAIL', ''))
    if kind == 'begin':
        said = lines(text)
        if rest.upper().startswith('VCARD'):
            return person(said.get('FN') or ','.join(said.get('N', '').split(';')[:2]), said.get('TEL', ''), said.get('EMAIL', ''))
        if said.get('DTSTART') and said.get('SUMMARY'):
            event = re.search(r'BEGIN:VEVENT.*END:VEVENT', text, re.S | re.I)
            day = re.sub(r'(\d{4})(\d\d)(\d\d).*', r'\1-\2-\3', said['DTSTART'])
            if event:
                return f'{said["SUMMARY"]} {day}', 'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//A52 Photo//EN\r\n' \
                       + '\r\n'.join(event[0].splitlines()) + '\r\nEND:VCALENDAR\r\n', said['SUMMARY']


def meaning(text):
    """What to show, a link for another app (see ACTS, an event as iCalendar text) or None, and what to copy"""
    try:
        link = urlsplit(text.strip())
        if link.scheme.lower() in ('http', 'https') and link.hostname:
            # The real host first, and in plain letters: what stands before an @ is only decoration.
            return link.hostname.encode('idna').decode() + link.path, text.strip(), text.strip()
    except ValueError:
        pass
    title, link, content = other(text) or (None, None, None)
    return (' '.join(title.split()), link, content) if title else (' '.join(text.split()), None, text)


def more(text):
    """What else stock offers, in its order: what the button says and the link, a contact as vCard text. Plain text can be searched for."""
    kind, _, rest = text.strip().partition(':')
    if kind.lower() == 'mecard':
        card = fields(rest)
        said = dict(N=';'.join(card.get('N', '').split(',', 1)), FN=person(card.get('N', ''), '', '')[0], TEL=card.get('TEL', ''), EMAIL=card.get('EMAIL', ''))
        text = '\r\n'.join(['BEGIN:VCARD', 'VERSION:3.0', *(f'{key}:{value}' for key, value in said.items() if value), 'END:VCARD', ''])
    elif kind.lower() == 'begin' and rest.upper().startswith('VCARD'):
        said = lines(text)
    else:
        return [] if meaning(text)[1] else [('Search the web', f'https://duckduckgo.com/?q={quote(text.strip(), safe="")}')]
    call, mail = number(said.get('TEL', '')), said.get('EMAIL')
    return [('Add to contacts', text)] + [('Call', f'tel:{call}'), ('Message', f'sms:{call}')] * bool(call) \
        + [('Email', f'mailto:{quote(mail or "", safe="@")}')] * bool(mail)


class Reader:
    """look() gets every viewfinder picture. found(text) is called from another thread while 'wanted' is set."""
    wanted = busy = False
    last = 0
    size = None         # of what the viewfinder shows of each picture

    def __init__(self, found):
        self.zbar, self.found = library(), found

    def look(self, pixels, width, height, planes):
        if self.wanted and self.zbar and not self.busy and time.monotonic() - self.last >= EVERY:
            self.busy, self.last = True, time.monotonic()
            threading.Thread(target=self.read, args=(pixels, width, height, *planes[:2]), daemon=True).start()

    def read(self, *picture):
        try:
            text = decode(self.zbar, *picture, self.size)
            if text and self.wanted:
                self.found(text)
        finally:
            self.busy = False
