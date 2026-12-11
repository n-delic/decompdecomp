"""An overlay linked without its KSEG0 bit loads its float pool as raw `lui $at` / `lwc1` numbers (no symbol, so the
target has no relocation). The candidate's literal source puts the floats in its own .rodata; the judge must place
that at the ROM's pool address, as it does for a jump table (#312), however the loads are scheduled."""
import subprocess
from pathlib import Path

import pytest

from decompnet import toolchains
from decompnet.rom import match
from decompnet.rom.split import AsmLine, RomFunction
from decompnet.rom.symbols import Symbol, SymbolTable

pytestmark = pytest.mark.skipif(toolchains.installed("gcc-2.7.2-kmc") is None, reason="needs gcc-2.7.2-kmc")

VRAM, ROM_BASE, POOL = 0x80137F00, 0x1000, 0x80137FFC  # the pool's two words sit either side of a 0x8000 carry
FLOATS = (0x3F800000, 0x40000000)

# the literal source's pool loads, as an overlay's raw `lui`/`lwc1` numbers in the ROM: one `lui` per load, the pool
# either side of a 0x8000 carry (the second load's offset is negative)
CANDIDATE = """
    .set noreorder
    .set noat
    .text
    .globl pick
pick:
    lui $at, %hi(fa)
    lwc1 $f0, %lo(fa)($at)
    lui $at, %hi(fb)
    lwc1 $f2, %lo(fb)($at)
    jr $ra
    nop
    .section .rodata
fa: .word 0x3F800000
fb: .word 0x40000000
"""


def _lo(addr):
    return addr & 0xFFFF


def _target():
    hi, hi2 = (POOL + 0x8000) >> 16, (POOL + 4 + 0x8000) >> 16
    assert hi != hi2
    words = [(0x0F << 26) | (1 << 16) | hi,
             (0x31 << 26) | (1 << 21) | (0 << 16) | _lo(POOL),
             (0x0F << 26) | (1 << 16) | hi2,
             (0x31 << 26) | (1 << 21) | (2 << 16) | _lo(POOL + 4),
             0x03E00008, 0]
    names = ("lui", "lui", "lwc1", "lwc1", "jr", "nop")
    lines = [AsmLine(ROM_BASE + 4 * i, VRAM + 4 * i, w, names[i], "") for i, w in enumerate(words)]
    return RomFunction("pick", VRAM, ROM_BASE, "ovl", lines, Path("pick.s"))


def test_raw_float_pool_loads_are_placed_at_the_roms_pool(tmp_path):
    tc = toolchains.require("gcc-2.7.2-kmc")
    (tmp_path / "p.s").write_text(CANDIDATE)
    subprocess.run([str(tc / "as"), "-mips3", "-G0", "-EB", "-o", str(tmp_path / "p.o"), str(tmp_path / "p.s")],
                   check=True, capture_output=True)
    syms = SymbolTable([Symbol("pick", VRAM, 0x18, "func")])
    target = match.target_from_split(_target(), syms.resolve)
    code = b"".join(ln.word.to_bytes(4, "big") for ln in _target().lines)
    rom = bytearray(ROM_BASE + 0x200)
    rom[ROM_BASE:ROM_BASE + len(code)] = code
    for i, w in enumerate(FLOATS):
        rom[ROM_BASE + 0xFC + 4 * i:ROM_BASE + 0x100 + 4 * i] = w.to_bytes(4, "big")

    def read(addr, n):
        if VRAM <= addr and addr + n <= VRAM + 0x200:
            return bytes(rom[ROM_BASE + addr - VRAM:ROM_BASE + addr - VRAM + n])
        return None

    result = match.link((tmp_path / "p.o").read_bytes(), "pick", target, syms, read)
    assert result.exact, result.problems
