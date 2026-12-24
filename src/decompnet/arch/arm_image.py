"""The original ARM shared ELF's GOT and PLT: evidence used by the judge, never guessed addresses (#133).

Dynamic relocations identify each GOT slot's symbol or local pointer. PLT instruction sequences identify the
slot a call stub uses. This works for renamed symbols through their address, and for unresolved imports by name.
"""

from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from io import BytesIO
from itertools import accumulate

import capstone
from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection


@dataclass
class Image:
    program: bytes = b""
    segments: list = field(default_factory=list)
    got_base: int | None = None
    slots: dict = field(default_factory=dict)  # slot -> (original name, address or None for an external import)
    plt: dict = field(default_factory=lambda: defaultdict(list))
    values: dict = field(default_factory=dict)
    imports: set = field(default_factory=set)
    types: dict = field(default_factory=dict)
    functions: set = field(default_factory=set)
    veneers: set = field(default_factory=set)
    bss: list = field(default_factory=list)
    thumb: set = field(default_factory=set)
    plt_values: dict = field(default_factory=lambda: defaultdict(list))
    # Every word the loader writes from a dynamic relocation (ABS32, GLOB_DAT, JUMP_SLOT, RELATIVE), wherever it is:
    # address -> (symbol name, or '' for RELATIVE; the address it holds once loaded, or None for an import). A
    # library's data tables hold these too, and their file words say nothing (BFD and LLD leave 0 under an ABS32
    # against a preemptible symbol), so the judge compares what each slot resolves to, never the file word alone
    # (#248: a table of zeros matched a table of imports; a correct local pointer beside an import was refused).
    # Kept apart from `slots` (the GOT, and imports), which drafts read as "this address names that symbol".
    dynamic: dict = field(default_factory=dict)
    # What says where a datum ends (arm_data.py): each sized symbol's (start, end), where any symbol is, and the
    # sections in memory: (start, end, whether the file holds no bytes for it)
    sized: set = field(default_factory=set)
    starts: set = field(default_factory=set)
    sections: list = field(default_factory=list)

    @cached_property
    def _slots(self):
        return sorted(self.dynamic)

    @cached_property
    def _starts(self):
        return sorted(self.starts)

    @cached_property
    def _spans(self):
        """The sized symbols in order, and the furthest end among each and those before it (one can hold others)."""
        spans = sorted(self.sized)
        return spans, list(accumulate((end for _, end in spans), max))

    def slots_in(self, start, end):
        """The dynamic slots in [start, end): words the loader writes a pointer into."""
        return self._slots[bisect_left(self._slots, start):bisect_left(self._slots, end)]

    def data_in(self, start, end):
        """The (start, end) of every sized symbol that has a byte in [start, end)."""
        spans, reach = self._spans
        found, i = [], bisect_left(spans, (end,)) - 1
        while i >= 0 and reach[i] > start:
            if spans[i][1] > start:
                found.append(spans[i])
            i -= 1
        return found[::-1]

    def blank_after(self, address):
        """Whether only zeros follow `address`, up to the next symbol or its section's end: whatever a datum that
        ends there might leave out, it holds nothing."""
        section = next((s for s in self.sections if s[0] < address <= s[1]), None)
        if section is None:
            return False
        i = bisect_left(self._starts, address)
        until = min(self._starts[i], section[1]) if i < len(self._starts) else section[1]
        if self.slots_in(address, until):
            return False
        if section[2] or address == until:
            return True
        rest = self.read(address, until - address)
        return rest is not None and not any(rest)

    def read(self, address, size):
        for vram, offset, length in self.segments:
            if vram <= address and address + size <= vram + length:
                at = offset + address - vram
                return self.program[at:at + size]
        return None

    def through_veneer(self, address):
        """Only recognised linker veneers; their bytes, target and instruction modes are all checked."""
        from .arm import arm_b_dest

        thumb = bool(address & 1 or address in self.thumb)
        address &= ~1
        if address in self.functions and address not in self.veneers:
            return address  # a named game function must be called by its own symbol, even if it happens to be a thunk
        data = self.read(address, 16) or self.read(address, 12)
        if data is None:
            return address
        if thumb and len(data) >= 12:
            reader = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
            reader.detail = True
            ins = list(reader.disasm(data[:12], address))
            if (len(ins) == 4 and [i.mnemonic for i in ins] == ['movw', 'movt', 'add', 'bx']
                    and ins[0].op_str.startswith('ip, #') and ins[1].op_str.startswith('ip, #')
                    and ins[2].op_str == 'ip, pc' and ins[3].op_str == 'ip'):
                immediate = ins[0].operands[1].imm | ins[1].operands[1].imm << 16
                return ((ins[2].address + 4) & ~3) + immediate & 0xFFFFFFFE
        if data[:4] in _THUMB_TO_ARM:
            dest = arm_b_dest(data, 4, address + 4)
            if dest is not None:
                return dest
            if len(data) >= 16 and data[4:12] == bytes.fromhex('00 c0 9f e5 0f f0 8c e0'):
                return (address + 16 + int.from_bytes(data[12:16], 'little')) & 0xFFFFFFFE
            return address
        if data[:4] == bytes.fromhex('04 f0 1f e5'):
            return int.from_bytes(data[4:8], 'little') & ~1
        if data[:8] == bytes.fromhex('00 c0 9f e5 1c ff 2f e1'):
            return int.from_bytes(data[8:12], 'little') & ~1
        if len(data) >= 16 and data[:12] == bytes.fromhex('04 c0 9f e5 0c c0 8f e0 1c ff 2f e1'):
            return (address + 12 + int.from_bytes(data[12:16], 'little')) & 0xFFFFFFFE
        return address

    def value(self, name, symbols):
        value = symbols.resolve(name)
        if value is not None:
            return value | (1 if value in self.thumb else 0)
        return self.values.get(name)

    def pointer(self, name, symbols, addend=0):
        value = self.value(name, symbols)
        if value is None:
            return None
        sym = symbols.by_name.get(name)
        function = self.types.get(name) == 'STT_FUNC' or sym is not None and sym.kind == 'func' or (value & ~1) in self.functions
        thumb = (value & 1) if function else 0
        return (((value & ~thumb) + addend) | thumb) & 0xFFFFFFFF

    def destinations(self, name, symbols):
        base = self.value(name, symbols)
        values = [] if base is None else [base]
        values += self.plt.get(name, [])
        if base is not None:
            values += self.plt_values.get(base, [])
        return values

    def slot_matches(self, slot, name, symbols):
        item = self.slots.get(slot)
        if item is None:
            return False
        original_name, value = item
        wanted = self.value(name, symbols)
        return value == wanted if value is not None and wanted is not None else original_name == name and value is None


# bx pc; then mov r8, r8, a nop, or newer ld.bfd's `b .-2`, none of which runs
_THUMB_TO_ARM = tuple(bytes.fromhex(f'78 47 {after}') for after in ('c0 46', '00 bf', 'fd e7'))


def plt_entries(data: bytes, address: int, slots: dict) -> dict[str, list[int]]:
    """Each PLT entry's import, by the GOT slot its ARM stub loads pc from: {name: [entry addresses]}.

    The NDK's ld.bfd puts `bx pc; mov r8, r8` before an entry that Thumb code calls (#248): Thumb callers BL to
    those 4 bytes, so the entry is recorded there too, with the low bit set (a Thumb destination keeps BL). Read a
    word at a time, so the Thumb half-words (no ARM instruction) never stop the disassembly of what follows."""
    reader = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM)
    reader.detail = True
    out: dict[str, list[int]] = defaultdict(list)
    base, entries, thumb = None, [], None
    for at in range(0, len(data) - 3, 4):
        here = address + at
        if data[at:at + 4] in _THUMB_TO_ARM:
            base, thumb = None, here | 1
            continue
        ins = next(reader.disasm(data[at:at + 4], here), None)
        ops = ins.operands if ins is not None else []
        if ins is not None and ins.mnemonic == 'add' and len(ops) >= 3 and ops[2].type == capstone.arm.ARM_OP_IMM:
            dst, src = ins.reg_name(ops[0].reg), ins.reg_name(ops[1].reg)
            encoded = int.from_bytes(ins.bytes, 'little')
            imm8, rotate = encoded & 255, ((encoded >> 8) & 15) * 2
            immediate = ((imm8 >> rotate) | (imm8 << (32 - rotate))) & 0xFFFFFFFF if rotate else imm8
            if dst in ('ip', 'r12') and src == 'pc':
                base, entries = here + 8 + immediate, [here]
                if thumb == (here - 4) | 1:
                    entries.append(thumb)
            elif dst in ('ip', 'r12') and src in ('ip', 'r12') and base is not None:
                base += immediate
            else:
                base = None
        elif (ins is not None and ins.mnemonic == 'ldr' and len(ops) == 2 and ins.reg_name(ops[0].reg) == 'pc'
              and base is not None):
            if ops[1].type == capstone.arm.ARM_OP_MEM and ins.reg_name(ops[1].mem.base) in ('ip', 'r12'):
                item = slots.get((base + ops[1].mem.disp) & 0xFFFFFFFF)
                if item is not None and item[0]:
                    out[item[0]] += entries
            base = None
        else:
            base = None
        thumb = None
    return dict(out)


@lru_cache(maxsize=3)
def image(program: bytes) -> Image:
    elf = ELFFile(BytesIO(program))
    result = Image(program=program)
    segments = [s for s in elf.iter_segments() if s['p_type'] == 'PT_LOAD']
    result.segments = [(s['p_vaddr'], s['p_offset'], s['p_filesz']) for s in segments]
    def word(address):
        for seg in segments:
            offset = address - seg['p_vaddr']
            if 0 <= offset <= seg['p_filesz'] - 4:
                at = seg['p_offset'] + offset
                return int.from_bytes(program[at:at + 4], 'little')
        return 0
    for section in elf.iter_sections():
        if section['sh_type'] in ('SHT_DYNSYM', 'SHT_SYMTAB'):
            for symbol in section.iter_symbols():
                name, value = symbol.name, symbol['st_value']
                kind = symbol['st_info']['type']
                if (isinstance(symbol['st_shndx'], int) and symbol['st_shndx'] and not name.startswith('$')
                        and kind not in ('STT_SECTION', 'STT_FILE', 'STT_TLS')):  # (a TLS symbol's value is an offset)
                    start = value & ~1 if kind == 'STT_FUNC' else value
                    result.starts.add(start)
                    if symbol['st_size']:
                        result.sized.add((start, start + symbol['st_size']))
                if name:
                    result.types[name] = symbol['st_info']['type']
                if symbol['st_shndx'] == 'SHN_UNDEF':
                    if name:
                        result.imports.add(name)
                elif name:
                    result.values[name] = value
                    if symbol['st_info']['type'] == 'STT_FUNC':
                        result.functions.add(value & ~1)
                        if name.endswith(('_from_thumb', '_from_arm', '_veneer')) or 'LongThunk_' in name:
                            result.veneers.add(value & ~1)
                    if symbol['st_info']['type'] == 'STT_FUNC' and value & 1:
                        result.thumb.add(value & ~1)
        if section['sh_type'] == 'SHT_DYNAMIC':
            for tag in section.iter_tags():
                if tag.entry.d_tag == 'DT_PLTGOT':
                    result.got_base = tag.entry.d_ptr
    result.bss = [(s['sh_addr'], s['sh_addr'] + s['sh_size']) for s in elf.iter_sections()
                  if s['sh_type'] == 'SHT_NOBITS' and s['sh_flags'] & 2]
    result.sections = [(s['sh_addr'], s['sh_addr'] + s['sh_size'], s['sh_type'] == 'SHT_NOBITS')
                       for s in elf.iter_sections() if s['sh_flags'] & 2 and not s['sh_flags'] & 0x400]  # not TLS
    got = elf.get_section_by_name('.got')
    # R_ARM_GOT_BREL is based at _GLOBAL_OFFSET_TABLE_, which LLD can place
    # in .got while DT_PLTGOT points at a separate .got.plt.
    if '_GLOBAL_OFFSET_TABLE_' in result.values:
        result.got_base = result.values['_GLOBAL_OFFSET_TABLE_']
    elif got is not None:
        result.got_base = got['sh_addr']
    got_ranges = [(s['sh_addr'], s['sh_addr'] + s['sh_size']) for s in elf.iter_sections()
                  if s.name in ('.got', '.got.plt')]
    for section in elf.iter_sections():
        if not isinstance(section, RelocationSection):
            continue
        symtab = elf.get_section(section['sh_link'])
        for rel in section.iter_relocations():
            at, kind = rel['r_offset'], rel['r_info_type']
            symbol = symtab.get_symbol(rel['r_info_sym'])
            if section['sh_flags'] & 2 and kind in (2, 21, 22, 23):  # SHF_ALLOC: the loader's own relocations
                if kind == 23:
                    result.dynamic[at] = ('', word(at))
                elif symbol['st_shndx'] == 'SHN_UNDEF':
                    result.dynamic[at] = (symbol.name, None)
                else:  # REL: the file word is the addend
                    result.dynamic[at] = (symbol.name, (symbol['st_value'] + (0 if kind == 22 else word(at)))
                                          & 0xFFFFFFFF)
            if kind in (2, 21, 22) and symbol['st_shndx'] == 'SHN_UNDEF' and symbol.name:
                result.slots[at] = (symbol.name, None)
            if not any(lo <= at < hi for lo, hi in got_ranges):
                continue
            if kind in (2, 21, 22):  # ABS32, GLOB_DAT, JUMP_SLOT
                value = None if symbol['st_shndx'] == 'SHN_UNDEF' else symbol['st_value']
                if value is not None and kind != 22:
                    value = (value + word(at)) & 0xFFFFFFFF
                result.slots[at] = (symbol.name, value)
            elif kind == 23:  # RELATIVE: file word is the local pointer before the loader adds the load bias
                result.slots[at] = ('', word(at))
    plt = elf.get_section_by_name('.plt')
    if plt is not None:
        for name, entries in plt_entries(plt.data(), plt['sh_addr'], result.slots).items():
            result.plt[name] += entries
    for name, value in result.values.items():
        result.plt_values[value] += result.plt.get(name, [])
    return result
