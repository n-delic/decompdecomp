"""ido_allocation: uopt's own register-allocation table for a candidate (compiler_passes, IDO).

uopt colours the values that live across blocks one at a time: in a non-leaf function highest priority first
(`adjsave`: loads and stores weighted 10 per loop level, less reload costs, over the range's size in blocks), in a
leaf in the order the values first appear; each takes its cheapest register
(docs/learnings/finding/ido-uopt-register-priority-and-order.md). uopt prints all of it with `-zdbug:5` (every live
range: priority, blocks, register) and `-zdbug:6` (the order it coloured them in, and the register), but the pinned
ido-static-recomp builds abort there (their libc shim's `ecvt` asserts). RetroReversing/ido-static-recomp's
v1.2-rr builds implement it; they are the `ido-7.1-listing` and `ido-5.3-listing` tools, which compile to the same
bytes as the pinned compilers (ido_stages checks each time).

The listing names values by their frame slot (`M -8`, a local; `P 4`, the second argument word), so `frame_names`
reads the candidate's own declarations to name them: cfe lays locals out downward from 0 in declaration order, each
at its natural alignment, inner blocks included, and arguments in their 4-byte words (a char's byte at +3, a short's
at +2, big-endian; a double at the next 8-aligned word). A declaration whose size it can't tell stops the naming
there: what follows is shown by its slot, never guessed."""
import re

# uopt's register numbers (uoptutil.c coloroffset): 1-13 caller-saved, 14-23 callee-saved, 24-35 floats
REGISTERS = (None, '$v0', '$v1', '$a0', '$a1', '$a2', '$a3', '$t0', '$t1', '$t2', '$t3', '$t4', '$t5', '$ra',
             '$s0', '$s1', '$s2', '$s3', '$s4', '$s5', '$s6', '$s7', '$fp', '$ra',
             '$f0', '$f2', '$f12', '$f14', '$f16', '$f18', '$f20', '$f22', '$f24', '$f26', '$f28', '$f30')
SIZES = {'char': 1, 'short': 2, 'int': 4, 'long': 4, 'float': 4, 'double': 8, 'long long': 8, 'void*': 4,
         's8': 1, 'u8': 1, 's16': 2, 'u16': 2, 's32': 4, 'u32': 4, 'f32': 4, 's64': 8, 'u64': 8, 'f64': 8,
         'bool': 1, 'size_t': 4, 'uintptr_t': 4}
TABLE_ROWS = 40

_ACTIVE = re.compile(r'>>>active<<<\{\s*(\d+)\|\s*(\d+)\}\s+(-?\d+)\s+(-?\d+)')
_ADJSAVE = re.compile(r'adjsave, hasstore:\s*(\S+)\s+(true|false)')
_UNIT = re.compile(r'- live bb -\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)')
_REACH = re.compile(r'- live bb \(default\) \(\s*\d+\) \[([^\]]*)\]')
_ORDER = re.compile(r'^\s*(\d+):\s*(\d+) (assigned \((constrained|unconstrained)\)\s+(-?\d+)|not colored)')
_ITAB = re.compile(r'^\{\s*(\d+)\|\s*(\d+)\}\s+(\d+) (isvar|isop|islda|isconst|issvar|isilda)\s+(.*)$')
_VAR = re.compile(r'([A-Z])\s+\d+\s+(-?\d+)')
_OP = re.compile(r'(\w+)((?:\{\s*\d+\|\s*\d+\}\s*)*)')
_REF = re.compile(r'\{\s*(\d+)\|\s*(\d+)\}')


def _count(members):
    """How many blocks a bit vector listing names: `3`, `3..   4`, comma separated."""
    total = 0
    for part in members.split(','):
        if '..' in part:
            low, high = (int(x) for x in part.split('..'))
            total += high - low + 1
        elif part.strip():
            total += 1
    return total


def live_ranges(listing):
    """Every live range `-zdbug:5` printed after global colouring: bit, its value's key ({hash|n}), the register
    (uopt's number; -1 memory), priority, uses and the size uopt divides by."""
    ranges, current = [], None
    for line in listing[listing.find('global coloring'):].split('\n'):
        if m := _ACTIVE.search(line):
            current = {'key': (int(m.group(1)), int(m.group(2))), 'bit': int(m.group(3)), 'reg': int(m.group(4)),
                       'units': [], 'reaching': 0, 'const': None}
            ranges.append(current)
        elif current is None:
            continue
        elif m := _ADJSAVE.search(line):
            current['priority'] = float(m.group(1))
        elif m := _UNIT.search(line):
            current['units'].append(tuple(int(x) for x in m.groups()))
        elif m := _REACH.search(line):
            current['reaching'] = _count(m.group(1))
        elif line.strip().lstrip('-').isdigit() and current.get('const') == '':
            current['const'] = line.strip()
        elif 'const------>' in line:
            current['const'] = ''
        elif line.startswith('% % %'):
            break
    for r in ranges:
        n = len(r['units']) + r['reaching']
        r['size'] = (n - 2) // 4 + 2 if n > 2 else n
        r['uses'] = sum(u[1] + u[2] for u in r['units'])
    return ranges


def colour_order(listing):
    """(bit, 'constrained' | 'unconstrained' | None for left in memory, register) in the order uopt coloured them
    (`-zdbug:6`)."""
    out = []
    for line in listing.split('\n'):
        if m := _ORDER.match(line):
            out.append((int(m.group(2)), m.group(4), int(m.group(5)) if m.group(5) else -1))
    return out


def expressions(listing):
    """{hash|n} -> what it is, from the last expression table before global colouring: ('var', memtype, offset) or
    ('op', name, operand keys)."""
    text = listing[:listing.find('global coloring')] if 'global coloring' in listing else listing
    table = {}
    for line in text.split('\n'):
        if m := _ITAB.match(line):
            key, kind, rest = (int(m.group(1)), int(m.group(2))), m.group(4), m.group(5)
            if kind in ('isvar', 'issvar') and (v := _VAR.match(rest)):
                table[key] = ('var', v.group(1), int(v.group(2)))
            elif kind == 'isop' and (o := _OP.match(rest)):
                table[key] = ('op', o.group(1).lstrip('u'),
                              [(int(a), int(b)) for a, b in _REF.findall(o.group(2))])
    return table


def describe(key, table, names, depth=3, top=True):
    """A value as the agent wrote it: a variable's name, a constant, or the expression built from them. Inside an
    expression a key the table lacks is a constant (`{3|0}` is 3); on its own it is one uopt made later."""
    item = table.get(key)
    if item is None:
        return str(key[0]) if key[1] == 0 and not top else 'a value uopt made'
    if item[0] == 'var':
        _, memtype, offset = item
        if memtype == 'R':
            return 'the return value'
        name = names.get((memtype, offset)) or _inside(names, memtype, offset)
        where = f"{'local' if memtype == 'M' else 'argument word' if memtype == 'P' else memtype} {offset}"
        return f'{name} ({where})' if name else where
    _, op, operands = item
    if depth <= 0:
        return f'{op}(...)'
    inner = [describe(k, table, names, depth - 1, top=False).split(' (')[0] for k in operands]
    symbol = {'add': '+', 'sub': '-', 'mpy': '*', 'div': '/', 'and': '&', 'ior': '|', 'xor': '^', 'shl': '<<',
              'shr': '>>'}.get(op)
    if symbol and len(inner) == 2:
        return f'({inner[0]} {symbol} {inner[1]})'
    if op == 'ilod' and len(inner) == 1:
        return f'*{inner[0]}'
    if op == 'ixa' and len(inner) == 2:
        return f'&{inner[0]}[{inner[1]}]'
    return f"{op}({', '.join(inner)})"


def _inside(names, memtype, offset):
    """`arr+4` for a slot inside an array or struct local frame_names placed (its size is kept as a third key)."""
    for (kind, start, *size), name in names.items():
        if kind == memtype and size and start < offset < start + size[0]:
            return f'{name}+{offset - start}'
    return None


# ---- naming frame slots from the candidate's C ----

_TYPEDEF = re.compile(r'typedef\s+((?:unsigned|signed|const|volatile|\s)*(?:long long|char|short|int|long|float|'
                      r'double|\w+))\s*(\*?)\s*(\w+)\s*;')


def _size(type_words, typedefs):
    words = [w for w in type_words.replace('*', ' * ').split()
             if w not in ('const', 'volatile', 'register', 'auto', 'unsigned', 'signed')]
    if '*' in words:
        return 4
    base = ' '.join(words) or 'int'
    if base in ('long long', 'long long int'):
        return 8
    if base in ('short int', 'long int'):
        base = base.split()[0]
    return SIZES.get(base, typedefs.get(base))


def typedef_sizes(header):
    """Sizes of the header's simple typedefs (`typedef unsigned char u8;`, a pointer typedef): what frame_names
    needs beyond C's own types."""
    sizes = {}
    for _ in range(2):  # (a typedef of a typedef)
        for base, star, name in _TYPEDEF.findall(header or ''):
            size = 4 if star else _size(base, sizes)
            if size:
                sizes[name] = size
    return sizes


def _declarators(text):
    """Split `a, *b, c[3] = {1, 2}` at its top-level commas."""
    parts, depth, cur = [], 0, ''
    for ch in text:
        if ch in '([{':
            depth += 1
        elif ch in ')]}':
            depth -= 1
        if ch == ',' and depth == 0:
            parts.append(cur)
            cur = ''
        else:
            cur += ch
    return parts + [cur]


def _declared(declarator, base_size):
    """(name, size, alignment) of one declarator, or None when it isn't a plain one."""
    left = declarator.split('=')[0].strip()
    m = re.match(r'^(\**)\s*(\w+)\s*((?:\[\s*\d+\s*\])*)$', left)
    if not m:
        return None
    pointer, name, dims = m.groups()
    size = 4 if pointer else base_size
    if size is None:
        return None
    count = 1
    for d in re.findall(r'\d+', dims):
        count *= int(d)
    return name, size * count, min(4 if pointer else base_size, 8)


_TYPE_START = re.compile(r'^\s*((?:(?:const|volatile|register|unsigned|signed|static|struct\s+\w+|long|short|'
                         r'\w+)\s+)+?)\s*(\**\s*\w+.*)$', re.S)


def frame_names(source, function, header=''):
    """{('M', offset) | ('P', offset): name} for the function's arguments and locals, by cfe's layout."""
    typedefs = typedef_sizes(header + '\n' + source)
    m = re.search(rf'\b{re.escape(function)}\s*\(([^)]*)\)\s*\{{', source)
    if not m:
        return {}
    names = {}
    word = 0
    for param in (p.strip() for p in m.group(1).split(',')):
        if not param or param == 'void' or param == '...':
            continue
        pm = re.match(r'^(.*?)(\w+)\s*((?:\[\s*\d*\s*\])*)$', param)
        if not pm:
            break
        size = 4 if pm.group(3) else _size(pm.group(1), typedefs)
        if size is None or size > 8:
            break
        if size == 8:
            word += word % 8
            names[('P', word)] = pm.group(2)
            word += 8
        else:
            names[('P', word + 4 - size)] = pm.group(2)
            if size < 4:
                names.setdefault(('P', word), pm.group(2))  # (a narrow argument stored back as its whole word)
            word += 4
    body, depth, end = source[m.end():], 1, 0
    for i, ch in enumerate(body):
        depth += ch == '{'
        depth -= ch == '}'
        if depth == 0:
            end = i
            break
    offset = 0
    for statement in re.split(r'[;{}]', body[:end]):
        statement = statement.strip()
        if not statement or re.match(r'(return|if|for|while|do|switch|case|else|goto|break|continue|default)\b',
                                     statement):
            continue
        tm = _TYPE_START.match(statement)
        if not tm or re.match(r'^\w+\s*[=(\[.\-+]', statement) or 'static' in tm.group(1).split():
            continue  # a statement, or a static (not on the frame)
        base = tm.group(1).strip()
        base_size = _size(base, typedefs)  # None for a type it doesn't know: _declared stops the naming there
        for declarator in _declarators(tm.group(2)):
            item = _declared(declarator, base_size)
            if item is None:
                return names  # a size it can't tell: every later slot would be a guess
            name, size, align = item
            offset = -((-offset + size + align - 1) // align * align)
            names[('M', offset)] = name
            if size > align:
                names[('M', offset, size)] = name  # (an array: _inside names its elements)
    return names


def table(regs_listing, order_listing, source, function, header='', rows=TABLE_ROWS):
    """The tool's text: each value uopt coloured, in its order, with its priority and register, then what it left in
    memory."""
    ranges = {r['bit']: r for r in live_ranges(regs_listing)}
    exprs = expressions(regs_listing)
    names = frame_names(source, function, header)
    order = colour_order(order_listing)
    if not ranges or not order:
        return ''
    out = ["uopt's colouring, in its order (priority = loads+stores weighted 10 per loop level, less reloads, over "
           "the blocks it spans; size is that divisor):"]
    left = []
    shown = 0
    for bit, kind, reg in order:
        r = ranges.get(bit, {})
        what = (f"the constant {r['const']}" if r.get('const') else
                describe(r['key'], exprs, names) if r else f'bit {bit}')
        if kind is None:
            left.append(f"  {what}: priority {r.get('priority', 0):g}")
            continue
        shown += 1
        if rows is not None and shown > rows:
            continue
        register = REGISTERS[reg] if 0 < reg < len(REGISTERS) else f'register {reg}'
        detail = (f"priority {r['priority']:g}, {r['uses']} use{'' if r['uses'] == 1 else 's'}, size {r['size']}"
                  if 'priority' in r else '')
        out.append(f"  {shown:>3}. {what} -> {register}"
                   + (f"  ({detail}{'; coloured in first-appearance order' if kind == 'unconstrained' else ''})"
                      if detail else ''))
    if rows is not None and shown > rows:
        out.append(f'  ... and {shown - rows} more')
    if left:
        out += ['Left in memory (priority 0 or below: too few uses for their loads and stores):', *left]
    out.append('Names come from your declarations by cfe\'s frame layout; a value shown by its slot came after a '
               'declaration whose size the tool could not tell.')
    return '\n'.join(out)
