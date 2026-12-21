"""Bounded original ROM data for m2c, resolved through the selected function's overlay reader."""
import re
import struct
from types import SimpleNamespace

from ..network import NetworkError
from ..rom.symbols import address_name

MAX_SYMBOLS = 16  # constants and strings; jump tables don't count (below)
MAX_BYTES = 4096
MAX_TOTAL = 16384
MAX_TABLES = 64
MAX_CASES = 256  # a table nothing but its words bounds
# A table whose size the function's own range check names may be longer: an N64 dispatch over entity kinds had
# 1,049 entries, and cut at 256 its draft had 9 of the switch's 74 calls.
MAX_CHECKED_CASES = 4096
# `lw $v0, %lo(D_80183198)($at)` followed by `jr $v0`: a dispatch through a table the symbol list calls data.
_DISPATCH = re.compile(r'\blw\s+(\$\w+),\s*%lo\((D_[0-9A-Fa-f]{8})\)\(\$\w+\)[^\n]*\n(?:[^\n]*\n){0,2}?[^\n]*\bjr\s+\1(?!\w)')
# A table the disassembler spelled from a symbol it lies inside (`%lo(func_80001500 + 0x20)`): the splitter filed
# the data holding it as part of that symbol. In an overlay game the symbol carries its segment
# (`D_801902B8_code_8018F070 + 0x558`), or is a local label of the code before it.
_TABLE_REF = re.compile(r'%lo\(\s*([.A-Za-z_][\w.]*)\s*(?:\+\s*(0x[0-9A-Fa-f]+|\d+)\s*)?\)')
_LOCAL_NAME = re.compile(r'\.L([0-9A-Fa-f]{8})(?:_\w+)?')
_TABLE_JUMP = re.compile(r'\bjr\s+\$(?!ra\b|31\b)\w+')
_RANGE_CHECK = re.compile(r'\bsltiu\s+\$\w+,\s*\$\w+,\s*(0x[0-9A-Fa-f]+|\d+)')
DISPATCH_WINDOW = 10  # lines before a `jr` that load its table's address and check its index


def case_limit(asm):
    """How many entries a table of this function may be read for: MAX_CASES, or the largest range check above it."""
    checks = (int(bound, 0) for bound in _RANGE_CHECK.findall(asm))
    return max([MAX_CASES, *(bound for bound in checks if bound <= MAX_CHECKED_CASES)])


def offset_dispatches(asm):
    """[(symbol, offset, range-check bound or None)] of each table loaded before a `jr`, however it is spelled. A lead
    only: `read` takes it for a table when the words there are this function's own instruction addresses."""
    lines, found = asm.splitlines(), {}
    for number, line in enumerate(lines):
        if not _TABLE_JUMP.search(line):
            continue
        window = '\n'.join(lines[max(0, number - DISPATCH_WINDOW):number])
        refs = _TABLE_REF.findall(window)
        if not refs:
            continue
        checks = _RANGE_CHECK.findall(window)
        found[(refs[-1][0], int(refs[-1][1] or '0', 0))] = int(checks[-1], 0) if checks else None
    return [(symbol, offset, bound) for (symbol, offset), bound in found.items()]


def case_target(word, instruction_addresses):
    """The function address a jump-table word names, or None. A game that patches its tables when it loads a
    segment keeps them in the ROM without the KSEG0 bit (`0x0025A1D8` for `0x8025A1D8`): 79 of a 2,465-function
    N64 game's open functions had no draft because no word of their table looked like one of their own
    instructions. The bit is added only when that makes a real instruction of this function, so a stray word is
    still not a case."""
    if word in instruction_addresses:
        return word
    high = word | 0x80000000
    return high if not word & 0x80000000 and high in instruction_addresses else None


def jump_table_extent(name, reader, instruction_addresses, endian, max_cases=MAX_CASES):
    """(address, size) of a jump table the symbol list doesn't have: its address is in its name (`jtbl_800E1DE8`)
    and it runs as long as its words are addresses of this function's own instructions. Nothing is invented: a word
    that is not a case target ends the table, and fewer than two cases is not a table. m2c can't resolve a `jr`
    without it, so a function whose table was missing from the symbols (Penny Racers: 40 of its 50 functions without
    a draft) got no draft at all."""
    match = address_name(name)  # (an overlay's own: jtbl_801223B0_code_8011A9B0)
    if not match or not name.startswith('jtbl_'):
        return None
    address = int(match[1], 16)
    cases = 0
    while cases < min(max_cases, MAX_CHECKED_CASES):
        word = reader(address + 4 * cases, 4)
        if word is None or len(word) != 4 or case_target(struct.unpack(endian + 'I', word)[0], instruction_addresses) is None:
            break
        cases += 1
    return (address, 4 * cases) if cases >= 2 else None


def guarded_table_sizes(asm):
    """Exact bounds for a direct MIPS dispatch guarded by an unsigned range check.

    Tables may be adjacent and point into the same function, so scanning until a non-case can swallow the next
    table. Only use a bound when the guard, scaled index, relocation and indirect jump form one straight sequence.
    """
    insns = []
    for line in asm.splitlines():
        line = re.sub(r"^\s*(?:/\*.*?\*/\s*)?", "", line).strip()
        if not line or line.endswith(':') or line.startswith(('glabel ', 'nonmatching ', 'endlabel ')):
            insns.append('')  # do not match across labels or other block boundaries
        else:
            insns.append(re.sub(r"\s*,\s*", ", ", re.sub(r"\s+", " ", line)))
    bounds = {}
    for i in range(len(insns) - 6):
        match = re.fullmatch(r"sltiu \$(\w+), \$(\w+), (0x[0-9A-Fa-f]+|\d+)", insns[i])
        if not match:
            continue
        result, index, size = match.groups()
        if result in (index, "at"):
            continue  # the comparison or address load would overwrite the index
        branch, shift, high, add, load, jump = insns[i + 1:i + 7]
        if not re.fullmatch(rf"beqz \${result}, \S+", branch):
            continue
        if not re.fullmatch(rf"sll \${result}, \${index}, (?:2|0x2)", shift):
            continue
        table = re.fullmatch(r"lui \$at, %hi\(((?:jtbl_|D_)[0-9A-Fa-f]{8}(?:_\w+)?)\)", high)
        if not table or not re.fullmatch(rf"addu \$at, \$at, \${result}", add):
            continue
        name = table[1]
        target = re.fullmatch(rf"lw \$(\w+), %lo\({name}\)\(\$at\)", load)
        if not target or not re.fullmatch(rf"jr \${target[1]}", jump):
            continue
        name = 'jtbl_' + name[2:] if name.startswith('D_') else name
        bound = int(size, 16 if size.lower().startswith("0x") else 10)
        if 2 <= bound <= MAX_CHECKED_CASES:
            bounds.setdefault(name, set()).add(bound)
    return {name: sizes.pop() for name, sizes in bounds.items() if len(sizes) == 1}


def beside_code_reader(rom, fn, reader):  # (`rom`: the bytes, or a function that returns them, read only when needed)
    """`reader`, then the ROM at the function's own offset between ROM and memory address for what no segment or
    loaded image covers: a game whose splat config lists only code has its jump tables and constants in the data
    that follows (Army Men: 100 functions without a draft, their tables sitting after the last code segment). Only
    for m2c's draft, never for the judge: a jump table is still checked against the function's own instruction
    addresses (`jump_table_extent`), so a wrong guess for an overlay finds no table rather than a false one."""
    try:
        vram, offset = fn['vram'], fn['rom_offset']
    except (KeyError, IndexError):  # (a row without them)
        return reader
    if not isinstance(vram, int) or not isinstance(offset, int):
        return reader
    delta = offset - vram

    def read(address, size):
        found = reader(address, size)
        if found is None and address + delta >= 0:
            data = rom() if callable(rom) else rom
            if address + delta + size <= len(data):
                return data[address + delta:address + delta + size]
        return found
    return read


def quiet_reader(net, proj, fn):
    """The function's reader, with an address that several overlays cover at different ROM offsets read as missing: the
    judge must refuse it, but here it stopped the whole draft (and with it the background drafter's look for drafts
    to remake) over one constant."""
    reader = net.reader(proj, fn)

    def read(address, size):
        try:
            return reader(address, size)
        except NetworkError:
            return None
    return read


def delta_readers(net, proj, fn):
    """Readers of the ROM at each segment's own ROM-to-address offset, for a table in data no segment lists: a game
    whose boot image holds its data after the code (a jump table at 0x800AD078, 79 functions) has them at the boot
    segment's offset, not at the function's overlay's. Each reader is wrong for most addresses, which is safe: a table
    is only accepted when its words are this function's own instruction addresses (`jump_table_extent`)."""
    try:
        data, segments = net._rom(proj)
    except Exception:  # (no ROM to read: nothing to offer)
        return []
    deltas = dict.fromkeys(s.rom_start - s.vram for s in segments)

    def reader(delta):
        def read(address, size):
            at = address + delta
            return data[at:at + size] if 0 <= at and at + size <= len(data) else None
        return read
    return [reader(delta) for delta in deltas]


def offset_tables(net, proj, fn, syms, asm, instruction_addresses, endian, supplied=()):
    """The tables `offset_dispatches` names and `read` has not supplied yet, each as `jtbl_<address>` data with a
    comment saying which spelling in the assembly it stands for (seeds renames those references, and m2c then drafts
    the whole switch). Without this m2c cut the switch: a sound library's three functions whose tables sat inside the
    symbol before them, and an overlay game's, spelled with their segment (`D_801902B8_code_8018F070 + 0x558`) or as
    a local label of the function before them."""
    out, reader, beside = [], None, None
    for symbol, offset, bound in offset_dispatches(asm)[:MAX_TABLES]:
        known = syms.by_name.get(symbol)
        spelled = address_name(symbol) or _LOCAL_NAME.fullmatch(symbol)
        base = known.address if known else int(spelled[1], 16) if spelled else None
        if base is None or base + offset in supplied:
            continue
        name = 'jtbl_%08X' % (base + offset)
        if reader is None:
            reader = quiet_reader(net, proj, fn)
            beside = beside_code_reader(lambda: net._rom(proj)[0], fn, reader)
        limit = bound if bound and 2 <= bound <= MAX_CHECKED_CASES else MAX_CASES
        for candidate in (beside, *delta_readers(net, proj, fn)):
            if extent := jump_table_extent(name, candidate, instruction_addresses, endian, limit):
                data = candidate(*extent)
                words = [w for (w,) in struct.iter_unpack(endian + 'I', data)]
                out.extend(['/* table-alias %s+0x%X %s */' % (symbol, offset, name), 'dlabel ' + name,
                            *('.word .L%08X' % case_target(w, instruction_addresses) for w in words)])
                break
    return out


def table_lines(lines):
    """The jump tables among `read`'s lines: their labels and words, without the constants and strings."""
    out, inside = [], False
    for line in lines:
        if line.startswith('dlabel '):
            inside = line.startswith('dlabel jtbl_')
        if inside and line.startswith(('dlabel ', '.word ')):
            out.append(line)
    return out


def read(net, proj, fn):
    """Supply known-size tables/constants and terminated strings; never invent missing bytes or case targets."""
    syms = net.symbols(proj['id'])
    reader = None
    asm = fn['asm'] or ''
    out = ['.section .rodata']; used = 0
    instruction_addresses = {int(m,16) for m in re.findall(r'/\*\s*\w+\s+([0-9A-F]{8})\s+\w+\s*\*/', asm)}
    names = sorted(set(re.findall(r'%(?:hi|lo)\(([A-Za-z_]\w*)\)', asm)))
    # Tables first, outside the constants' limits: m2c can't decompile a function with any `jr` whose table is
    # missing, while a missing constant only costs a named global. A large state machine (a 4,399-instruction N64
    # function with 18 tables) got 4 of them after its constants and no draft at all.
    # A table the splitter did not name `jtbl_` (it sits in data no segment lists, so it is only `D_80183198`) is
    # still supplied under that name: seeds renames the draft's references to it. Without it m2c cut the switch.
    dispatched = {'jtbl_' + found[2][2:]: found[2] for found in _DISPATCH.finditer(asm)}
    names = [name for name in names if name not in dispatched.values()] + sorted(dispatched)
    names.sort(key=lambda name: not name.startswith('jtbl_'))
    bounds = guarded_table_sizes(asm)
    longest = case_limit(asm)
    count = tables = 0
    beside = []
    found_readers = {}

    def table_reader():  # (only tables, which are checked against the function's own addresses)
        if not beside:
            beside.append(beside_code_reader(lambda: net._rom(proj)[0], fn, reader))
        return beside[0]
    endian = '>' if net.cfg(proj).get('big_endian', True) else '<'
    for name in names:
        symbol = syms.by_name.get(name)
        if (not symbol or not symbol.size) and name.startswith('jtbl_'):
            if reader is None:
                reader = quiet_reader(net, proj, fn)
            for candidate in (table_reader(), *delta_readers(net, proj, fn)):
                if extent := jump_table_extent(name, candidate, instruction_addresses, endian, bounds.get(name, longest)):
                    symbol = SimpleNamespace(address=extent[0], size=extent[1], kind='jtbl')
                    found_readers[name] = candidate
                    break
        if not symbol:
            continue
        table = name.startswith('jtbl_') or symbol.kind == 'jtbl'
        string = name.startswith('STR_') or symbol.kind == 'string'
        constant = name.startswith(('RO_', 'FLT_', 'DBL_')) or symbol.kind == 'rodata'
        size = symbol.size or (4 if name.startswith('FLT_') else 8 if name.startswith('DBL_') else 0)
        if not (table or string or constant) or not 0 < size <= (4 * MAX_CHECKED_CASES if table else MAX_BYTES):
            continue
        if table and tables >= MAX_TABLES:
            continue
        if not table and (count >= MAX_SYMBOLS or used + size > MAX_TOTAL):
            break
        if reader is None:
            reader = quiet_reader(net, proj, fn)
        data = (found_readers.get(name) or (table_reader() if table else reader))(symbol.address, size)
        if data is None or len(data) != size:
            continue
        if table:
            if len(data) % 4:
                continue
            # Keep the exact symbolic name in this overlay, even if another alias shares its RAM address.
            words = [w for (w,) in struct.iter_unpack(endian+'I', data)]
            while len(words) > 2 and words[-1] == 0:
                words.pop()  # alignment padding the data file counted into the table; m2c rejects it as a case
            if instruction_addresses and case_target(words[0], instruction_addresses) is None:
                continue  # another overlay's bytes at this address: m2c refuses them, and offset_tables tries the rest
            body = ['.word .L%08X' % case_target(w, instruction_addresses) if case_target(w, instruction_addresses) else '.word 0x%08X' % w
                    for w in words]
        elif string and b'\0' in data:
            value = data.split(b'\0',1)[0]
            if any(b < 32 or b >= 127 for b in value):
                continue
            escaped = value.decode('ascii').replace('\\', '\\\\').replace('"','\\"')
            body = ['.asciz "'+escaped+'"']
            tail = data[len(value)+1:]
            if tail:
                body.append('.byte '+', '.join('0x%02X' % b for b in tail))
        else:
            body = ['.byte '+', '.join('0x%02X' % b for b in data[i:i+16]) for i in range(0,len(data),16)]
        out.extend(['dlabel '+name, *body])
        if table:
            tables += 1
        else:
            count += 1; used += len(data)
    supplied = {int(found[1], 16) for line in out if (found := address_name(line.removeprefix('dlabel ')))
                and line.startswith('dlabel jtbl_')}
    supplied |= {syms.by_name[name].address for line in out if line.startswith('dlabel ')
                 and (name := line.removeprefix('dlabel ')) in syms.by_name}
    out.extend(offset_tables(net, proj, fn, syms, asm, instruction_addresses, endian, supplied))
    return out
