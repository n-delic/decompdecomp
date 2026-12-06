"""Recompute the N64 ROM header CIC checksum (bytes 0x10..0x18) after modifying ROM contents.

Real hardware and mupenRE's IPL3 verify the CIC checksum over 0x1000..0x101000 at boot and halt if it does not match.
Used when building shifted ROMs for shiftability checks (port/shiftability.py).
"""
from __future__ import annotations

import struct
import zlib

_BOOT_CIC = {
    0x6170A4A1: (6101, 0xF8CA4DDC),
    0x90BB6CB5: (6102, 0xF8CA4DDC),
    0x0B050EE0: (6103, 0xA3886759),
    0x98BC2C86: (6105, 0xDF26F436),
    0xACC8580A: (6106, 0x1FEA617A),
}
_DEFAULT_CIC = (6102, 0xF8CA4DDC)
_N64_START = 0x1000
_N64_END = 0x101000


def detect_cic(image: bytes) -> tuple[int, int]:
    """Identify the CIC chip and checksum seed from the IPL3 boot code at 0x40..0x1000."""
    if len(image) < _N64_START:
        return _DEFAULT_CIC
    boot_crc = zlib.crc32(image[0x40:_N64_START]) & 0xFFFFFFFF
    return _BOOT_CIC.get(boot_crc, _DEFAULT_CIC)


def compute_checksum(image: bytes) -> tuple[int, int]:
    """Compute (crc1, crc2) for a big-endian (.z64) N64 ROM image."""
    cic, seed = detect_cic(image)
    buf = image if len(image) >= _N64_END else image + b"\0" * (_N64_END - len(image))
    t1 = t2 = t3 = t4 = t5 = t6 = seed
    mask = 0xFFFFFFFF
    unpack_from = struct.unpack_from
    for offset in range(_N64_START, _N64_END, 4):
        (d,) = unpack_from(">I", buf, offset)
        if ((t6 + d) & mask) < t6:
            t4 = (t4 + 1) & mask
        t6 = (t6 + d) & mask
        t3 ^= d
        rot = d & 0x1F
        r = (((d << rot) | (d >> (32 - rot))) & mask) if rot else d
        t5 = (t5 + r) & mask
        if t2 > d:
            t2 ^= r
        else:
            t2 ^= t6 ^ d
        if cic == 6105:
            (w,) = unpack_from(">I", buf, 0x750 + (offset & 0xFF))
            t1 = (t1 + (w ^ d)) & mask
        else:
            t1 = (t1 + (t5 ^ d)) & mask
    if cic == 6103:
        crc1 = ((t6 ^ t4) + t3) & mask
        crc2 = ((t5 ^ t2) + t1) & mask
    elif cic == 6106:
        crc1 = (((t6 * t4) & mask) + t3) & mask
        crc2 = (((t5 * t2) & mask) + t1) & mask
    else:
        crc1 = (t6 ^ t4 ^ t3) & mask
        crc2 = (t5 ^ t2 ^ t1) & mask
    return crc1, crc2


def fix_checksum(image: bytes) -> bytes:
    """Return a copy of `image` with its header CRC1/CRC2 (0x10..0x18) recomputed."""
    if len(image) < 0x18:
        return image
    crc1, crc2 = compute_checksum(image)
    out = bytearray(image)
    struct.pack_into(">II", out, 0x10, crc1, crc2)
    return bytes(out)
