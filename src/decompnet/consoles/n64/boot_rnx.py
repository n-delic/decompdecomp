"""Recover the audited programs stored in CRC-checked RNX pages.

A ROM can keep two such page streams that the same loader decodes over the same address: a small boot program and,
before it in the ROM, the program the game runs (about 1.2 MB, 900 functions, linked at the same 0x800b82b0). Each
stream is listed with its own bounds, expanded size, code range and digest, so a changed byte in either is refused.
"""

import hashlib
import struct

from decompassets import rnc

SOURCE = 0x6fe48c
END = 0x70f7d0
OUTPUT_SIZE = 0xc8648
CODE_START = 0xc4d0
CODE_END = 0x196b4
# The game's own program: the stream before the boot program's. Its first 0xdbd0 bytes are strings and tables, its
# code runs to 0x65448 (the last function's return), and the rest is data.
GAME_SOURCE = 0x6c49f0
GAME_END = 0x6fe48c
GAME_OUTPUT_SIZE = 0x135858
GAME_CODE_START = 0xdbd0
GAME_CODE_END = 0x65448
GAME_OUTPUT_DIGEST = 'd5e4e125c612358fd1155f152e6f22d90ff04a676de220bb37270199b67114ae'
LOADER_DIGEST = '685b75d22595b2287e87b4c4684952deb8400256441f0efe39d74c0b1addc6d7'
OUTPUT_DIGEST = '4d854292a9a8360287eba408aff2a6c0bd958c07564415f333064e2ba4f2318c'


def _streams():
    """(source, end, expanded size, code start, code end, digest) of each audited stream, boot program first."""
    return ((SOURCE, END, OUTPUT_SIZE, CODE_START, CODE_END, OUTPUT_DIGEST),
            (GAME_SOURCE, GAME_END, GAME_OUTPUT_SIZE, GAME_CODE_START, GAME_CODE_END, GAME_OUTPUT_DIGEST))


def _decode(rom, source, end, output_size):
    """Decode bounded RNC pages and fills through the stream terminator."""
    if end > len(rom):
        return None
    at = source
    output = bytearray()
    try:
        while at + 4 <= end:
            tag = rom[at:at + 4]
            if tag == b'END!':
                return bytes(output) if at + 4 == end and len(output) == output_size else None
            if tag == b'FILL':
                if at + 8 > end:
                    return None
                size, fill, reserved = struct.unpack_from('>HBB', rom, at + 4)
                if not size or reserved:
                    return None
                output.extend(bytes([fill]) * size)
                at += 8
            elif tag in (b'RNX\1', b'RNC\1'):
                if at + 18 > end:
                    return None
                size, packed = struct.unpack_from('>II', rom, at + 4)
                following = at + ((18 + packed + 7) & ~7)
                if not 0 < size <= 0x4000 or not 0 < packed <= 0x4040 or following > end:
                    return None
                if any(rom[at + 18 + packed:following]):
                    return None
                output.extend(rnc.unpack(b'RNC\1' + rom[at + 4:at + 18 + packed]))
                at = following
            else:
                return None
            if len(output) > output_size:
                return None
    except (rnc.RncError, ValueError, struct.error):
        return None
    return None


def present(rom):
    """Identify the audited bytes before the loader's own mapping is discovered.

    The boot program must be there (the loader is its proof); the game's own program is added when its stream
    decodes to its audited bytes too, and left out, never guessed, when it does not."""
    if hashlib.sha256(rom[0xa6d8:0xa980]).hexdigest() != LOADER_DIGEST:
        return None
    programs = []
    for index, (source, end, size, _, code_end, digest) in enumerate(_streams()):
        payload = _decode(rom, source, end, size)
        if payload is None or hashlib.sha256(payload).hexdigest() != digest:
            if index == 0:
                return None
            continue
        programs.append((0x800b82b0, payload[:code_end], payload[code_end:]))
    return tuple(programs)


def code_start(text):
    """Where the code begins in a program `present` returned (its first bytes are strings and tables)."""
    for _, _, _, start, end, _ in _streams():
        if end == len(text):
            return start
    return CODE_START


def find(rom, boot_ranges):
    """Require the audited loader at its verified address and its decoded image."""
    if not any(start <= 0xa6d8 and end >= 0xa980 and base + 0xa6d8 - start == 0x80009ad8
               for start, end, base in boot_ranges):
        return None
    return present(rom)
