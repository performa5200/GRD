"""Read original GR DIGITAL compression counters; never modifies input."""
import json
import struct
import sys
from PIL import Image


def parse(note):
    marker = b'[Ricoh Camera Info]\xff'
    if not isinstance(note, bytes) or not note.startswith(b'Ricoh\0') or note.count(marker) != 1:
        raise ValueError('Unrecognized Ricoh MakerNote; no compression count inferred.')
    start = note.index(marker) + len(marker)
    if start + 2 > len(note):
        raise ValueError('Truncated Ricoh info directory.')
    count = struct.unpack_from('>H', note, start)[0]
    if count != 22 or start + 2 + count*12 + 4 > len(note):
        raise ValueError('Unsupported Ricoh info layout.')
    matches = []
    for i in range(count):
        tag, kind, length, value = struct.unpack_from('>HHII', note, start+2+i*12)
        if tag == 2:
            if kind != 4 or length != 1:
                raise ValueError('Unexpected compression counter type.')
            matches.append(value)
    if len(matches) != 1:
        raise ValueError('Missing or duplicate compression counter.')
    value = matches[0]
    return dict(raw_word=f'{value:08x}', stage_counter=value >> 24,
                later_adjustment_counter=(value >> 16) & 255, quantizer=value & 65535,
                limits='Counters include thinout stages; not full-image pass counts or duration.')


if __name__ == '__main__':
    for name in sys.argv[1:]:
        with Image.open(name) as photo:
            result = parse(photo.getexif().get_ifd(34665).get(37500))
        print(json.dumps(dict(photo=name, **result), indent=2))
