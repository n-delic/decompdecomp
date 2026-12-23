"""Temporary objdiff views of MIPS relocatable objects objdiff would refuse: section addresses, oversized symbols."""

from __future__ import annotations

from pathlib import Path

from elftools.common.exceptions import ELFError
from elftools.elf.elffile import ELFFile


def view(path: Path, directory: Path, cache: dict[Path, Path]) -> Path:
    """Clear nonzero section addresses, and end oversized symbols with their section, in a temporary ELF32 MIPS
    ET_REL view.

    ET_REL symbols and relocations are section-relative. Some assemblers nevertheless assign addresses to the
    sections; objdiff can reject those objects as having symbols outside their sections. It also rejects a symbol
    that runs past its section's end, which a project's own tool leaves when it cuts the zero padding off a section
    (a constant array of zeros at the end of .rodata). Preserve the original object, all contents, relocations and
    the symbols' names and addresses. Do not touch executables, other architectures, or malformed ELF.
    """
    path = path.resolve()
    if path in cache:
        return cache[path]
    result = path
    try:
        with path.open('rb') as f:
            elf = ELFFile(f)
            if elf.elfclass != 32 or elf.header['e_type'] != 'ET_REL' or elf.header['e_machine'] != 'EM_MIPS':
                return path
            sections = list(elf.iter_sections())
            # (offset in the file, the 32-bit word to put there)
            patches = [(int(elf.header['e_shoff']) + i * int(elf.header['e_shentsize']) + 12, 0)
                       for i, section in enumerate(sections) if i and section['sh_addr']]
            order = 'little' if elf.little_endian else 'big'
            for table in sections:
                if table['sh_type'] != 'SHT_SYMTAB':
                    continue
                for n, symbol in enumerate(table.iter_symbols()):
                    index = symbol['st_shndx']
                    if not isinstance(index, int) or not 0 < index < len(sections):
                        continue  # (undefined, absolute, common)
                    start = symbol['st_value'] - sections[index]['sh_addr']
                    room = sections[index]['sh_size'] - start
                    if 0 <= start and 0 <= room < symbol['st_size']:
                        patches.append((table['sh_offset'] + n * table['sh_entsize'] + 8, room))
            if not patches:
                return path
            f.seek(0)
            data = bytearray(f.read())
        if any(offset + 4 > len(data) for offset, _ in patches):
            return path
        for offset, word in patches:
            data[offset:offset + 4] = word.to_bytes(4, order)
        result = directory / f'{len(cache)}.o'
        result.write_bytes(data)
    except (OSError, ELFError, ValueError, IndexError):
        pass
    cache[path] = result
    return result
