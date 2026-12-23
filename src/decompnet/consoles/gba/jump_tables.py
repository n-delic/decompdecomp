"""A Thumb switch's arms, disassembled for the drafts and briefs.

luvdis follows `mov pc, rN` nowhere: the jump table, the case arms and their literal pools are written as `.byte` rows
with no labels, so m2c had nothing to draft a `switch` from (every open function with a table in a GBA game had no draft;
one of 204 instructions was exact from a hand-written draft of 19 cases). This reads those bytes back as a listing: the
table as `.4byte` rows of labels (in `.text`: m2c reads a table only there), the arms as instructions with labels, their pool words as `.4byte`. Anything that
doesn't read as exactly that leaves the listing as it was. The bytes the judge compares are untouched."""
import re
import struct

import capstone

_ADDR_LABEL = re.compile(r'^_([0-9A-F]{8}):', re.M)
_BYTES = re.compile(r'^\s*\.byte\s+(.*)$')
_LITERAL = re.compile(r'^(_([0-9A-F]{8}):\s*\.4byte\s+)(0x[0-9A-F]{8})\s*$')
_UNCONDITIONAL = ('b', 'bx')


def switch_listing(asm: str, name_at) -> str:
    """`asm` with every switch's `.byte` rows written out. `name_at`: address -> (symbol, offset into it)."""
    if not re.search(r'^\s*mov\s+pc,\s*r\d', asm, re.M):
        return asm
    lines = asm.split('\n')
    tables: list[int] = []
    at = 0
    while at < len(lines):
        if not _BYTES.match(lines[at]):
            at += 1
            continue
        end = at
        while end < len(lines) and _BYTES.match(lines[end]):
            end += 1
        written = _switch(lines, at, end, name_at, tables)
        if written is None:
            at = end
            continue
        lines[at:end] = written
        at += len(written)
    if not tables:
        return asm
    for table in tables:
        # the pool word that holds the table's address names it, so m2c reads it as the switch's table
        for k, line in enumerate(lines):
            found = _LITERAL.match(line)
            if found and int(found[3], 16) == table:
                lines[k] = f'{found[1]}_{table:08X}'
    return '\n'.join(lines)


def _switch(lines: list[str], start: int, stop: int, name_at, tables: list) -> list[str] | None:
    """The `.byte` rows `lines[start:stop]` as a jump table and its arms, or None when they aren't one. The table's
    address is added to `tables`."""
    before = _LITERAL.match(lines[start - 1]) if start else None
    if not before:
        return None
    base = int(before[2], 16) + 4  # the rows start right after the pool word that precedes them
    table = int(before[3], 16)
    if not base <= table <= base + 2 or table % 4:
        return None
    try:
        data = bytes(int(v, 16) for row in lines[start:stop] for v in _BYTES.match(row)[1].split(','))
    except ValueError:
        return None
    end = base + len(data)
    after = next((m for line in lines[stop:] if (m := _ADDR_LABEL.match(line))), None)
    if after and int(after[1], 16) != end:
        return None
    known = set(int(a, 16) for a in _ADDR_LABEL.findall('\n'.join(lines)))
    targets, pos = [], table
    while pos + 4 <= end and (not targets or pos < min(t for t in targets if t > table)):
        word = struct.unpack_from('<I', data, pos - base)[0]
        if not (table < word < end or word in known):
            return None
        targets.append(word)
        pos += 4
    if not targets or not any(t > table for t in targets) or pos != min(t for t in targets if t > table):
        return None
    missing: set[int] = set()  # branch targets in the code after the rows that luvdis gave no label
    arms = _arms(data, base, pos, end, known, set(targets), name_at, missing)
    if arms is None or not _label(lines, stop, end, missing):
        return None
    tables.append(table)
    return [f'_{table:08X}:', *(f'.4byte _{target:08X}' for target in targets), *arms]


def _label(lines: list[str], at: int, address: int, missing: set[int]) -> bool:
    """Writes a `_ADDR:` line in front of each instruction after the rows (`lines[at]` is at `address`) a branch of
    an arm goes to (the arms of a switch end in the middle of its common code). False when one isn't there."""
    places = []
    wanted = sorted(missing)
    while wanted and at < len(lines):
        line = lines[at].strip()
        if found := _ADDR_LABEL.match(line):
            address = int(found[1], 16)
            line = line[found.end():].strip()
        if not line or line.startswith('@'):
            at += 1
            continue
        if address == wanted[0]:
            places.append((at, wanted.pop(0)))
        if found := _BYTES.match(line):
            size = len(found[1].split(','))
        elif line.startswith(('.4byte', '.word')):
            size = 4
        elif line.startswith(('.2byte', '.short', '.hword')):
            size = 2
        else:
            size = 4 if re.match(r'bl\s', line) else 2
        address += size
        at += 1
    for index, target in reversed(places):
        lines.insert(index, f'_{target:08X}:')
    return not wanted


def _arms(data: bytes, base: int, code: int, end: int, known: set, targets: set, name_at,
          missing: set[int]) -> list[str] | None:
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    pool: dict[int, int] = {}
    decoded: dict[int, str] = {}
    labels = {t for t in targets if code <= t < end}
    pos, stopped = code, False
    while pos < end:
        if pos in pool:
            pos, stopped = pos + 4, True
            continue
        if stopped and pos % 4 == 2 and data[pos - base:pos - base + 2] == b'\0\0':
            pos += 2  # alignment before a pool
            continue
        ins = next(md.disasm(data[pos - base:pos - base + 4], pos, 1), None)
        if ins is None or ins.address + ins.size > end:
            return None
        op, name = ins.op_str, ins.mnemonic
        literal = re.fullmatch(r'(r\d), \[pc(?:, #(0x[0-9a-f]+|\d+))?\]', op) if name == 'ldr' else None
        if literal:
            at = ((pos + 4) & ~3) + int(literal[2] or '0', 0)
            if code <= at <= end - 4:
                pool[at] = struct.unpack_from('<I', data, at - base)[0]
                labels.add(at)
                op = f'{literal[1]}, _{at:08X} @ =0x{pool[at]:08X}'
            elif at in known:
                op = f'{literal[1]}, _{at:08X}'
            else:
                return None
        elif (name.startswith('b') and name not in ('bx', 'blx', 'bic', 'bics')) and op.startswith('#'):
            target = int(op[1:], 0)
            if name == 'bl':
                symbol, offset = name_at(target)
                op = symbol if symbol and not offset else f'sub_{target:08X}'
            else:
                if code <= target < end:
                    labels.add(target)
                elif target >= end and target not in known:
                    missing.add(target)
                elif target not in known:
                    return None
                op = f'_{target:08X}'
        elif name == 'mov' and op.startswith('pc,'):
            return None  # a switch inside an arm: its table would need the same reading again
        decoded[pos] = f'{name} {op}'.strip()
        stopped = name in _UNCONDITIONAL
        pos += ins.size
    if not labels <= decoded.keys() | pool.keys():
        return None
    out = []
    for at in range(code, end, 2):
        if at in pool:
            value = pool[at]
            symbol, offset = name_at(value & ~1) if value & 1 and 0x08000000 <= value < 0x0A000000 else (None, 1)
            out.append(f'_{at:08X}: .4byte {symbol if symbol and not offset else f"0x{value:08X}"}')
        elif at in decoded:
            if at in labels:
                out.append(f'_{at:08X}:')
            out.append(f'\t{decoded[at]}')
    return out
