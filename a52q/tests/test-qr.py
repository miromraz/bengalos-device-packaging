#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""QR codes of A52 Photo: codes turned, small and in padded rows, and what is made of their text. Needs libzbar."""
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'photos'))
import qr

# "https://example.org/a52", 25 x 25, one row per word
CODE = """
1fd387f 105d941 1747c5d 1744e5d 175ec5d 1052c41 1fd557f 0017700 1cdc5f3 12acaeb 085229d 1528528 025b361
0b09363 1969fcd 068f5b8 1c605f2 0014511 1fce951 1050713 174b7f1 1741496 17557bb 105b3f0 1fddd49"""


def plane(size, turn=0, width=1440, height=1080, row=1472, at=(500, 300)):
    """The code in a noisy grey picture. size: pixels of one module"""
    rows = [f'{int(r, 16):025b}' for r in CODE.split()]
    for _ in range(turn):
        rows = [''.join(r) for r in zip(*rows[::-1])]
    noise = random.Random(1)
    pixels = bytearray(noise.choices(range(120, 180), k=row * height))
    side = 33 * size        # with the quiet zone
    for y in range(side):
        line = bytearray()
        for x in range(33):
            inside = 4 <= x < 29 and 4 <= y // size < 29
            line += bytes([40 if inside and rows[y // size - 4][x - 4] == '1' else 200]) * size
        start = (at[1] + y) * row + at[0]
        pixels[start:start + side] = line
    return bytes(9) + bytes(pixels), width, height, 9, row


zbar = qr.library()
for size, turn in ((12, 0), (12, 1), (6, 2), (4, 3)):
    start = time.monotonic()
    assert qr.decode(zbar, *plane(size, turn)) == 'https://example.org/a52', (size, turn)
    print(f'{size} pixels per module, turned {turn}x: {(time.monotonic() - start) * 1e3:.0f} ms with the drawing')
edge = plane(4, at=(20, 300))
assert qr.decode(zbar, *edge) and not qr.decode(zbar, *edge, (1080, 1080)), 'a square viewfinder does not show this one'
assert qr.decode(zbar, *plane(4), (1080, 1080))
empty = bytes(120 + i % 7 for i in range(1472 * 1080))
start = time.monotonic()
assert qr.decode(zbar, empty, 1440, 1080, 0, 1472) is None
print(f'no code: {(time.monotonic() - start) * 1e3:.0f} ms')

for text, want in (('https://example.org/a52?x=1', ('example.org/a52', 'https://example.org/a52?x=1', 'https://example.org/a52?x=1')),
                   ('https://bank.example@evil.test/login', ('evil.test/login', *['https://bank.example@evil.test/login'] * 2)),
                   ('http://b\u00fccher.example/', ('xn--bcher-kva.example/', *['http://b\u00fccher.example/'] * 2)),
                   ('javascript:alert(1)', ('javascript:alert(1)', None, 'javascript:alert(1)')),
                   ('file:///etc/passwd', ('file:///etc/passwd', None, 'file:///etc/passwd')),
                   ('WIFI:T:WPA;S:My\\;Net;P:a\\:b\\\\c;;', ('Wi-Fi My;Net', 'WIFI:T:WPA;S:My\\;Net;P:a\\:b\\\\c;;', 'a:b\\c')),
                   ('tel:+1 555-0100', ('+1 555-0100', 'tel:+15550100', '+1 555-0100')),
                   ('tel:*21*5550100#', ('tel:*21*5550100#', None, 'tel:*21*5550100#')),      # would divert all calls
                   ('SMSTO:5550100:See you & me', ('5550100 See you & me', 'sms:5550100?body=See%20you%20%26%20me', 'See you & me')),
                   ('sms:5550100?body=a%20b', ('5550100 a b', 'sms:5550100?body=a%20b', 'a b')),
                   ('mailto:a@example.org?subject=x', ('a@example.org', 'mailto:a@example.org?subject=x', 'a@example.org')),
                   ('MATMSG:TO:a@example.org;SUB:x\\;y;BODY:z;;', ('a@example.org', 'mailto:a@example.org?subject=x%3By&body=z', 'a@example.org')),
                   ('geo:48.8584,2.2945?q=tower', ('48.8584, 2.2945', 'geo:48.8584,2.2945', '48.8584,2.2945')),
                   ('geo:1,2.3.4', ('geo:1,2.3.4', None, 'geo:1,2.3.4')),
                   ('MECARD:N:Doe,John;TEL:5550100;EMAIL:a@example.org;;', ('John Doe (5550100)', 'tel:5550100', '5550100')),
                   ('BEGIN:VCARD\r\nN:Doe;John;;;\r\nTEL;TYPE=CELL:555\r\n 0100\r\nEND:VCARD', ('John Doe (5550100)', 'tel:5550100', '5550100')),
                   ('BEGIN:VCARD\nEND:VCARD', ('BEGIN:VCARD END:VCARD', None, 'BEGIN:VCARD\nEND:VCARD')),
                   ('BEGIN:VEVENT\nSUMMARY:Lunch\\, late\nDTSTART;TZID=Europe/Paris:20270105T120000\nEND:VEVENT',
                    ('Lunch, late 2027-01-05', '\r\n'.join(('BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//A52 Photo//EN', 'BEGIN:VEVENT', 'SUMMARY:Lunch\\, late',
                                                          'DTSTART;TZID=Europe/Paris:20270105T120000', 'END:VEVENT', 'END:VCALENDAR', '')), 'Lunch, late')),
                   ('two\nlines', ('two lines', None, 'two\nlines')), ('https://[bad', ('https://[bad', None, 'https://[bad'))):
    assert qr.meaning(text) == want, (text, qr.meaning(text))

card = 'BEGIN:VCARD\r\nFN:John Doe\r\nTEL:+1 555-0100\r\nEMAIL:a@example.org\r\nEND:VCARD'
assert qr.more(card) == [('Add to contacts', card), ('Call', 'tel:+15550100'), ('Message', 'sms:+15550100'), ('Email', 'mailto:a@example.org')]
assert qr.more('MECARD:N:Doe,John;EMAIL:a@example.org;;') == [
    ('Add to contacts', 'BEGIN:VCARD\r\nVERSION:3.0\r\nN:Doe;John\r\nFN:John Doe\r\nEMAIL:a@example.org\r\nEND:VCARD\r\n'), ('Email', 'mailto:a@example.org')]
assert qr.more('two\nwords & more') == [('Search the web', 'https://duckduckgo.com/?q=two%0Awords%20%26%20more')]
assert not qr.more('https://example.org') and not qr.more('tel:5550100')

with tempfile.TemporaryDirectory() as folder:       # a saved picture, the code small in a large one
    for size, big in ((6, (1440, 1080)), (4, (4000, 3000))):
        picture = Path(folder) / 'code.png'
        pixels, width, height, start, row = plane(size, 1, *big, row=big[0])
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'gray', '-s', f'{width}x{height}', '-i', '-', picture],
                       input=pixels[start:], check=True)
        assert qr.in_picture(picture) == 'https://example.org/a52', size

found = []
reader = qr.Reader(found.append)
picture = plane(8)
place = picture[0], *picture[1:3], picture[3:]
reader.look(*place)
time.sleep(.3)
assert not found            # not asked to
reader.wanted = True
for _ in range(12):
    reader.look(*place)
    time.sleep(.1)
time.sleep(.5)
assert 2 <= len(found) <= 3 and set(found) == {'https://example.org/a52'}, found
print('PASS')
