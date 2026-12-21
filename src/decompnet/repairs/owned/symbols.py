# Owned by the app from decomp-repair v0.6.716 (src/decomprepair/symbols.py, sha256 13d008beff8b92093d9069cff3ed35300b333dbad17010fc34c57e43b3df42f0). Changed here
# since: names with their overlay segment's suffix (SEGMENT_NAME, SymbolTable.scopes). The symbol table is plain Python data the Rust library takes as tables, so it stays Python (AGPL-3.0-only, as the
# library and this app; see LICENSE). docs/RUST_REPAIR_MIGRATION.md, "Owned modules".
"""Names for addresses in a ROM project.

Every address splat found has an automatic name that carries its address (func_80001234,
D_80012340, jtbl_...). Users and agents rename them as they learn what things are; the table
maps every name, automatic or chosen, back to its address. Matching works on addresses, so a
rename never breaks a match.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass

# Automatic names spell their address: splat/spimdisasm (func_, D_...), luvdis and pret (sub_, gUnknown_), IDA style.
# an automatic name says its address. splat writes one below 0x10000000 without leading zeros (an N64 segment's data:
# D_B0069D8 is 0x0B0069D8): such a name didn't resolve, and 255 functions of an N64 game that load one couldn't match
# (a number in their C is lui+ori, the game's symbol lui+addiu)
AUTO_NAME = re.compile(r"^(?:func|D|B|jtbl|L|RO|STR|FLT|DBL|bss|data|sub|gUnknown|unk|off|dword|word|byte|loc)_([0-9A-Fa-f]{1,8})(?:_(?:overlay_[0-9]{3}|ovl_[0-9]{2,3}))?$")
# An overlay's labels carry its segment's name, since overlays share addresses: D_8014D820_code_801445C0_124F70,
# jtbl_80123400_raw_slot_03. SCOPED_NAME splits one into its address and its suffix: only the project's own segments say
# whether the suffix is real (SymbolTable.scopes). SEGMENT_NAME is the shape alone, for code that asks whether a name was
# generated and has no project to ask: every overlay segment's name ends in a number, so a chosen name like
# D_80012340_backup is not taken for one.
SCOPED_NAME = re.compile(r"^(?:func|D|B|jtbl|RO|STR|FLT|DBL)_([0-9A-F]{7,8})_([A-Za-z]\w*)$")
SEGMENT_NAME = re.compile(r"^(?:func|D|B|jtbl|RO|STR|FLT|DBL)_([0-9A-F]{7,8})_[a-z][a-z_]*(?:_[0-9A-F]+)+$")
IDENT = re.compile(r"^[A-Za-z_]\w*$")
# GAS/compiler-local labels are metadata, never C function names or source-file paths.
ASM_LOCAL = re.compile(r"^\.L[A-Za-z0-9_.$]+$")


def address_name(name: str) -> re.Match | None:
    """The match of a name made from an address, with or without its overlay segment's suffix (group 1: the address),
    judged by its shape alone. To link a name, ask SymbolTable.resolve, which knows the project's segments."""
    return AUTO_NAME.fullmatch(name) or SEGMENT_NAME.fullmatch(name)


def layout_scopes(segments) -> dict[str, tuple[int, int]]:
    """SymbolTable.scopes from an exported build's segments (build.json): the addresses each holds, .bss included."""
    scopes = {}
    for segment in segments:
        if segment.get("kind") != "code" or not segment.get("name"):
            continue
        start = segment["vram"]
        loaded = start + (segment.get("end") or segment["start"]) - segment["start"]
        scopes[segment["name"]] = (start, max(loaded, (segment.get("bss_vram") or loaded) + (segment.get("bss_size") or 0)))
    return scopes


@dataclass
class Symbol:
    name: str
    address: int
    size: int = 0
    kind: str = "data"  # func | data | string | jtbl | bss


class SymbolTable:
    def __init__(self, symbols: list[Symbol] | None = None, scopes=None):
        # segment name -> (first address, address after its .bss), or a function that reads them, called when a name
        # first needs them: most tables never do, and the .bss sizes are in the project's split configuration.
        self._scopes = scopes
        self.by_name: dict[str, Symbol] = {}
        self.by_addr: dict[int, Symbol] = {}
        self.starts: list[int] = []  # every symbol's address, sorted (for bisect)
        for s in symbols or []:
            self.add(s, reindex=False, alias=True)
        self.reindex_symbols()

    @property
    def scopes(self) -> dict[str, tuple[int, int]]:
        scopes = self._scopes  # (read once: another thread may be filling it in)
        if callable(scopes):
            scopes = self._scopes = scopes()
        return scopes or {}

    @scopes.setter
    def scopes(self, scopes) -> None:
        self._scopes = scopes

    def __getstate__(self) -> dict:
        return {**self.__dict__, "_scopes": self.scopes}  # (what a table sent to another process can carry)

    def reindex_symbols(self) -> None:
        self.starts = sorted(self.by_addr)

    def add(self, sym: Symbol, reindex: bool = True, *, alias: bool = False) -> None:
        old = self.by_addr.get(sym.address)
        if old is not None and old.name != sym.name and not alias:
            self.by_name.pop(old.name, None)
        self.by_name[sym.name] = sym
        self.by_addr[sym.address] = sym
        if reindex:
            self.reindex_symbols()

    def alias(self, sym: Symbol) -> None:
        """Another name for an address that already has one: overlays load different functions at one address, and
        each twin's name must resolve (#117 review), while name_at keeps the address's one name."""
        self.by_name.setdefault(sym.name, sym)

    def copy(self) -> SymbolTable:
        """An independent table with the same names, aliases included (rebuilding one from by_name drops them)."""
        clones = {id(s): Symbol(s.name, s.address, s.size, s.kind) for s in [*self.by_name.values(), *self.by_addr.values()]}
        out = SymbolTable(scopes=lambda: self.scopes)
        out.by_name = {n: clones[id(s)] for n, s in self.by_name.items()}
        out.by_addr = {a: clones[id(s)] for a, s in self.by_addr.items()}
        out.starts = list(self.starts)
        return out

    def rename(self, old: str, new: str) -> Symbol:
        sym = self.by_name.pop(old)
        sym.name = new
        self.by_name[new] = sym
        return sym

    def resolve(self, name: str) -> int | None:
        """Address for a name: a known symbol, an automatic name like D_80012340, or one with its overlay's suffix
        (D_8014D820_code_801445C0) when that is a segment of this project and holds the address. The assembly and the
        drafts made from it use the suffixed names, and overlays share addresses: a suffix that is no segment, or one
        whose segment ends before the address, names nothing."""
        sym = self.by_name.get(name)
        if sym is not None:
            return sym.address
        m = AUTO_NAME.match(name)
        if m:
            return int(m.group(1), 16)
        m = SCOPED_NAME.fullmatch(name)
        scope = self.scopes.get(m.group(2)) if m else None
        address = int(m.group(1), 16) if scope else 0
        return address if scope and scope[0] <= address < scope[1] else None

    def name_at(self, address: int) -> tuple[str, int]:
        """(name, offset) for an address: an exact symbol, the symbol that contains it, or an automatic name."""
        sym = self.by_addr.get(address)
        if sym is not None:
            return sym.name, 0
        i = bisect.bisect_right(self.starts, address) - 1
        if i >= 0:
            start = self.starts[i]
            sym = self.by_addr[start]
            if address < start + sym.size:
                return sym.name, address - start
        return f"D_{address:08X}", 0

    def next_after(self, address: int) -> int | None:
        """The first symbol's address above `address` (where the ROM's next datum starts, as splat labels it)."""
        i = bisect.bisect_right(self.starts, address)
        return self.starts[i] if i < len(self.starts) else None

    def label(self, address: int) -> str:
        name, off = self.name_at(address)
        return f"{name}+0x{off:X}" if off else name
