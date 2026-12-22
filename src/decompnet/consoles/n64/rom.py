"""N64 ROM images: byte order, header, and a first guess at the compiler.

Only facts read from the user's own file. Nothing here identifies a game against a database.
"""

from __future__ import annotations

import hashlib
import os
import struct
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

import rabbitizer

from ...rom import RomError

MAGIC = {
    b"\x80\x37\x12\x40": "z64",  # big-endian, the native byte order
    b"\x37\x80\x40\x12": "v64",  # 16-bit byte-swapped (Doctor V64)
    b"\x40\x12\x37\x80": "n64",  # 32-bit little-endian
}
REGIONS = {
    "A": "All regions", "B": "Brazil", "C": "China", "D": "Germany", "E": "North America", "F": "France",
    "G": "Gateway 64 (NTSC)", "H": "Netherlands", "I": "Italy", "J": "Japan", "K": "Korea", "L": "Gateway 64 (PAL)",
    "N": "Canada", "P": "Europe", "S": "Spain", "U": "Australia", "W": "Scandinavia", "X": "Europe", "Y": "Europe",
}
MIN_SIZE = 0x40000  # 256 KiB: smaller than any cartridge, but leaves room for homebrew
MAX_SIZE = 64 * 1024 * 1024


@dataclass
class RomInfo:
    title: str
    game_code: str
    region: str
    version: int
    entrypoint: int
    crc1: int
    crc2: int
    size: int
    sha1: str
    byte_order: str  # the format the file came in; we always work on z64
    compiler_guess: str  # "IDO" or "KMC"

    def to_dict(self) -> dict:
        return asdict(self)


def to_z64(data: bytes) -> tuple[bytes, str]:
    """Normalize a ROM image to big-endian (z64) and report the byte order it came in."""
    fmt = MAGIC.get(data[:4])
    if fmt is None:
        raise RomError("this doesn't look like an N64 ROM image (.z64, .n64 or .v64)")
    if len(data) % 4:
        raise RomError("ROM size is not a multiple of 4 bytes; the file may be truncated")
    return _z64_chunk(data, fmt), fmt


def z64_file_sha1(path: Path) -> tuple[str, str] | None:
    """Return (normalized SHA-1, source byte order) for a cartridge image, streaming large files."""
    with path.open("rb") as stream:
        fmt = MAGIC.get(stream.read(4))
        if fmt is None:
            return None
        stream.seek(0)
        if path.stat().st_size % 4:
            raise RomError("ROM size is not a multiple of 4 bytes; the file may be truncated")
        digest = hashlib.sha1()
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(_z64_chunk(chunk, fmt))
    return digest.hexdigest(), fmt


def _z64_chunk(chunk: bytes, fmt: str) -> bytes:
    if fmt == "v64":
        data = bytearray(chunk)
        data[0::2], data[1::2] = chunk[1::2], chunk[0::2]
        return bytes(data)
    if fmt == "n64":
        data = bytearray(chunk)
        data[0::4], data[1::4], data[2::4], data[3::4] = (
            chunk[3::4], chunk[2::4], chunk[1::4], chunk[0::4])
        return bytes(data)
    return chunk


def copy_z64_file(src: Path, dest: Path) -> None:
    """Write a normalized cartridge image atomically, leaving the supplied file unchanged."""
    tmp = None
    try:
        with src.open("rb") as source:
            fmt = MAGIC.get(source.read(4))
            if fmt is None or src.stat().st_size % 4:
                raise RomError("this doesn't look like a complete N64 ROM image")
            source.seek(0)
            with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=".rom-", delete=False) as out:
                tmp = Path(out.name)
                for chunk in iter(lambda: source.read(1 << 20), b""):
                    out.write(_z64_chunk(chunk, fmt))
                out.flush()
                os.fsync(out.fileno())
        os.replace(tmp, dest)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def z64_file_md5(path: Path) -> str | None:
    """The MD5 of a cartridge image in big-endian (.z64) order, whatever order the file is in; None when it isn't an
    N64 image. Projects that check their original with a `checksum.md5` (the Zelda decomps) name no SHA-1."""
    try:
        with path.open("rb") as source:
            fmt = MAGIC.get(source.read(4))
            if fmt is None or path.stat().st_size % 4:
                return None
            source.seek(0)
            digest = hashlib.md5()
            for chunk in iter(lambda: source.read(1 << 20), b""):
                digest.update(_z64_chunk(chunk, fmt))
    except OSError:
        return None
    return digest.hexdigest()


@dataclass(frozen=True)
class RomFileHashes:
    source_sha1: str
    byte_order: str | None
    normalized_sha1: str | None
    conversion: str

    def describe(self) -> str:
        order = {"z64": "big endian (.z64)", "v64": "16-bit byte-swapped (.v64)",
                 "n64": "little endian (.n64)"}.get(self.byte_order, "not recognized as a raw N64 ROM")
        lines = [f"Supplied file SHA-1: {self.source_sha1}", f"Detected byte order: {order}",
                 f"Big-endian conversion: {self.conversion}"]
        if self.normalized_sha1:
            lines.append(f"Big-endian (.z64) SHA-1: {self.normalized_sha1}")
        if not self.byte_order:
            lines.append("Select an extracted .z64, .v64 or .n64 cartridge image if this file is an archive or container.")
        return "\n".join(lines)


def file_hashes(path: Path, source_sha1: str | None = None) -> RomFileHashes:
    """Describe both the supplied bytes and the normalization actually checked, without changing the file."""
    if source_sha1 is None:
        with path.open("rb") as stream:
            source_sha1 = hashlib.file_digest(stream, "sha1").hexdigest()
    with path.open("rb") as stream:
        fmt = MAGIC.get(stream.read(4))
    if fmt is None:
        return RomFileHashes(source_sha1, None, None, "not attempted; the N64 header was not recognized")
    if fmt == "z64" and path.stat().st_size % 4 == 0:
        return RomFileHashes(source_sha1, fmt, source_sha1, "not needed; the supplied image is already big endian")
    try:
        normalized = z64_file_sha1(path)
    except RomError as e:
        return RomFileHashes(source_sha1, fmt, None, f"failed: {e}")
    conversion = ("not needed; the supplied image is already big endian" if fmt == "z64"
                  else f"attempted from .{fmt} to big endian (.z64)")
    return RomFileHashes(source_sha1, fmt, normalized[0] if normalized else None, conversion)


def _text(raw: bytes) -> str:
    for enc in ("ascii", "shift_jis"):
        try:
            return raw.decode(enc).rstrip("\0 ").strip()
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1").rstrip("\0 ").strip()


def guess_compiler(rom: bytes, start: int = 0x1000, limit: int = 0x100000) -> str:
    """IDO prefers `b` (beq $zero, $zero) for unconditional jumps inside functions; GCC (KMC) uses `j`.
    The same heuristic splat uses; good enough to pick a default the user can change."""
    jumps = branches = 0
    for (word,) in struct.iter_unpack(">I", rom[start:min(len(rom), start + limit)]):
        insn = rabbitizer.Instruction(word)
        if not insn.isImplemented():
            break
        if insn.uniqueId == rabbitizer.InstrId.cpu_j:
            jumps += 1
        elif insn.uniqueId == rabbitizer.InstrId.cpu_b:
            branches += 1
    return "IDO" if branches > jumps else "KMC"


def read_info(data: bytes) -> tuple[bytes, RomInfo]:
    """(z64 bytes, header info) for a ROM image, or RomError with a message for the user."""
    if len(data) < MIN_SIZE:
        raise RomError(f"file is too small to be an N64 ROM ({len(data)} bytes)")
    if len(data) > MAX_SIZE:
        raise RomError("file is larger than any N64 cartridge (64 MiB)")
    rom, fmt = to_z64(data)
    entry, = struct.unpack(">I", rom[8:12])
    crc1, crc2 = struct.unpack(">II", rom[0x10:0x18])
    code = _text(rom[0x3B:0x3F])
    info = RomInfo(
        title=_text(rom[0x20:0x34]) or "Untitled",
        game_code=code,
        region=REGIONS.get(code[3:4], "Unknown region") if len(code) == 4 else "Unknown region",
        version=rom[0x3F],
        entrypoint=entry,
        crc1=crc1,
        crc2=crc2,
        size=len(rom),
        sha1=hashlib.sha1(rom).hexdigest(),
        byte_order=fmt,
        compiler_guess=guess_compiler(rom),
    )
    if not 0x80000000 <= entry < 0x80800000:
        raise RomError(f"the header's entry point 0x{entry:08X} is not in N64 RAM; is this a real ROM image?")
    return rom, info


def bss_start(rom: bytes) -> int | None:
    """Where the program's .bss starts, from the boot stub at the entry point (ROM 0x1000), which libultra games
    begin with: `lui $t0, hi; addiu $t0, $t0, lo` (or `ori`), then a loop storing zero through $t0. Some stubs
    set $sp first (two games kept 180 KB of boot data unknown for it). None when the entry doesn't start that way:
    the game boots its own way, and its data has to be found otherwise."""
    if len(rom) < 0x1040:
        return None
    words = struct.unpack(">16I", rom[0x1000:0x1040])
    at = 0
    while at < 3 and words[at] >> 16 in (0x3C1D, 0x27BD, 0x37BD):  # lui/addiu/ori of $sp
        at += 1
    if words[at] >> 16 != 0x3C08:  # lui $t0
        return None
    # its other half, with `lui $t1` sometimes scheduled between them
    low_at = next((i for i in range(at + 1, at + 4) if words[i] >> 16 in (0x2508, 0x3508)), None)
    if low_at is None:
        return None
    high, low = words[at] & 0xFFFF, words[low_at] & 0xFFFF
    if words[low_at] >> 16 == 0x2508:  # addiu $t0, $t0
        start = ((high << 16) + (low - 0x10000 if low & 0x8000 else low)) & 0xFFFFFFFF
    else:  # ori $t0, $t0
        start = (high << 16) | low
    # the loop that clears it: `sw $zero, x($t0)` soon after
    if not any(w >> 16 == 0xAD00 for w in words[at + 2:at + 12]):
        return None
    return start if 0x80000000 <= start < 0x80800000 else None
