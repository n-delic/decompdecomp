"""Assembly for m2c from a game whose FPU holds a double in one register (`-mfp64`, the N64's Status.FR=1).

m2c reads a double as an even/odd pair (`$f0` is `$f0:$f1`). Code built for the 64-bit register file loads a
double into any register, odd ones too (`ldc1 $f1, ...; mul.d $f0, $f0, $f1`), and keeps a single in `$f1` while
`$f0` holds a double. m2c then prints `(second half of f64)` in the C, which no compiler reads: 226 of a
2,465-function N64 game's open functions had no draft for that alone, and so nothing for the Deep Permuter to search.

`pair_free` renames registers, in one function, so that every double sits in an even register whose odd neighbour
nobody else uses. The values do not change, only the names m2c reads, and the C it prints never names a register.
A function with no double in an odd register (every `-mfp32` game, and all code without doubles) comes back
unchanged: there an odd register next to a double *is* its second half, and renaming it would break the pair.
The module reads assembly text only.
"""
import re

# The names the listing may use for $f0..$f31 (the N64 and PlayStation ABI's, then the plain numbers).
_ABI = ('fv0', 'fv0f', 'fv1', 'fv1f', 'ft0', 'ft0f', 'ft1', 'ft1f', 'ft2', 'ft2f', 'ft3', 'ft3f',
        'fa0', 'fa0f', 'fa1', 'fa1f', 'ft4', 'ft4f', 'ft5', 'ft5f',
        'fs0', 'fs0f', 'fs1', 'fs1f', 'fs2', 'fs2f', 'fs3', 'fs3f', 'fs4', 'fs4f', 'fs5', 'fs5f')
_NUMBER = {name: i for i, name in enumerate(_ABI)} | {f'f{i}': i for i in range(32)}
_REGISTER = re.compile(r'\$(f(?:[vats]\d+f?|\d+))\b')
_LINE = re.compile(r'^(?P<head>(?:\s*/\*.*?\*/)?\s*)(?P<op>[a-z][\w.]*)(?P<rest>\s+.*)?$')
# Registers m2c gives a meaning to (the result, the first two arguments): never a rename's target.
_SPECIAL = {0, 12, 14}
# Where a renamed value may go: temporaries first, then the registers a call preserves.
_POOL = (2, 4, 6, 8, 10, 16, 18, 20, 22, 24, 26, 28, 30)
_CONVERSIONS = ('cvt', 'trunc', 'round', 'ceil', 'floor')
_SINGLE_MOVES = ('lwc1', 'swc1', 'mtc1', 'mfc1')
_DOUBLE_MOVES = ('ldc1', 'sdc1', 'dmtc1', 'dmfc1')


def _roles(op: str, count: int) -> list[str] | None:
    """'d' (a double) or 's' (a single) for each floating-point operand of an instruction, in order."""
    if op in _DOUBLE_MOVES:
        return ['d']
    if op in _SINGLE_MOVES:
        return ['s']
    parts = op.split('.')
    if len(parts) == 3 and parts[0] in _CONVERSIONS:
        return ['d' if kind in 'dl' else 's' for kind in parts[1:]]
    if len(parts) >= 2 and parts[-1] in ('s', 'd', 'w', 'l'):
        return ['d' if parts[-1] in 'dl' else 's'] * count
    return None


def _operands(rest: str) -> list[str]:
    return [item.strip() for item in re.sub(r'#.*', '', rest or '').split(',') if item.strip()]


_GPR = ('zero', 'at', 'v0', 'v1', 'a0', 'a1', 'a2', 'a3', 't0', 't1', 't2', 't3', 't4', 't5', 't6', 't7',
        's0', 's1', 's2', 's3', 's4', 's5', 's6', 's7', 't8', 't9', 'k0', 'k1', 'gp', 'sp', 'fp', 'ra')
_MEMORY = re.compile(r'^(?:(%lo\(\s*(\w+)(?:\s*\+\s*(0x[0-9a-fA-F]+|\d+))?\s*\)|(-?(?:0x[0-9a-fA-F]+|\d+)))\()?\s*\$(\w+)\)?$')


def _memory_key(operand: str):
    """(base, symbol, offset) of `0x638($a0)` or `%lo(sym + 0x4)($at)`, so that two words can be compared."""
    match = _MEMORY.match(operand.replace(' ', ''))
    if not match:
        return None
    number = match[3] or match[4] or '0'
    return match[5], match[2], int(number, 0)


def _composed(moves: list[tuple[int, str, int, list[str]]]) -> set[int]:
    """Even registers whose odd neighbour is the other half of a double built or taken apart as two singles
    (`lwc1 $f0, 4(a0)` with `lwc1 $f1, 0(a0)`, `mtc1 $a2, $f12` with `mtc1 $a3, $f13`): m2c's own pairing."""
    found = set()
    for index, op, number, operands in moves:
        if number % 2 or not operands:
            continue
        for other_index, other_op, other, other_operands in moves:
            # (two moves with a conversion between them are two values: `mtc1 $v0, $f2; cvt.d.w $f2, $f2; mtc1 $v1, $f3`)
            if other_op != op or other != number + 1 or not other_operands or abs(other_index - index) > 1:
                continue
            if op in ('mtc1', 'mfc1'):
                names = [_GPR.index(o.lstrip('$')) if o.lstrip('$') in _GPR else -1 for o in (operands[0], other_operands[0])]
                if -1 not in names and abs(names[0] - names[1]) == 1:
                    found.add(number)
            else:
                a, b = _memory_key(operands[-1]), _memory_key(other_operands[-1])
                if a and b and a[:2] == b[:2] and abs(a[2] - b[2]) == 4:
                    found.add(number)
    return found


def _zero_pairs(moves: list[tuple[int, str, int, list[str]]]) -> set[int]:
    """Even registers a double 0.0 was built in under -mfp32: `mtc1 $zero, $f0; mtc1 $zero, $f1`. Both come from the
    same register, so `_composed`'s adjacent pair of registers never saw them."""
    return {number for index, op, number, operands in moves
            if op == 'mtc1' and not number % 2 and operands == ['$zero']
            and any(other_op == op and other == number + 1 and others == ['$zero'] and abs(other_index - index) <= 1
                    for other_index, other_op, other, others in moves)}


_WORD = re.compile(r'^\s*(?:/\*.*?\*/\s*)?(?P<op>[ls]wc1)\s+\$(?P<reg>\w+),\s*%lo\((?P<sym>[^()]+)\)\((?P<base>\$\w+)\)\s*$')
# a split's name for an address, whatever it took the bytes for (`D_80100000`, `.L80100004_code`)
_ADDRESS = re.compile(r'^(?:\w*?_|\.L)(?P<address>[0-9A-Fa-f]{8})(?:_\w+)?$')
_REFERENCE = re.compile(r'^\s*(?P<sym>[.\w]+)\s*(?P<add>[+-]\s*(?:0x[0-9A-Fa-f]+|\d+))?\s*$')
_JUMP = re.compile(r'^\s*(?:/\*.*?\*/\s*)?[bj]\w*\s')
WORD_BYTES = 4
PAIR_WINDOW = 8  # instructions; IDO moves one or two of a double's neighbours between its words


def double_words(first: str, second: str) -> str | None:
    """The symbol of the double that two consecutive lines load or store a word at a time (`-mips1`: the odd register
    has the word at the lower address, the even one the word after it, in either order), or None."""
    one, two = _WORD.match(first), _WORD.match(second)
    if not one or not two or (one['op'], one['base']) != (two['op'], two['base']):
        return None
    numbers = [_NUMBER.get(word['reg']) for word in (one, two)]
    if None in numbers or numbers[0] ^ 1 != numbers[1]:
        return None
    low, high = (one, two) if numbers[0] % 2 else (two, one)
    a, b = _position(low['sym']), _position(high['sym'])
    return low['sym'] if a and b and a[0] == b[0] and b[1] - a[1] == WORD_BYTES else None


def _position(reference: str) -> tuple[str, int] | None:
    """(what the offset counts from, offset) of a `%lo` reference: `D_80100000 + 0x4` counts from address 0, a name
    without an address from itself."""
    found = _REFERENCE.match(reference)
    if not found:
        return None
    offset = int((found['add'] or '0').replace(' ', ''), 0)
    address = _ADDRESS.match(found['sym'])
    return ('', int(address['address'], 16) + offset) if address else (found['sym'], offset)


def next_word(reference: str) -> str:
    """The `%lo` reference of the word after `reference`'s, from the same symbol."""
    found = _REFERENCE.match(reference)
    offset = int((found['add'] or '0').replace(' ', ''), 0) + WORD_BYTES
    return f"{found['sym']} {'-' if offset < 0 else '+'} 0x{abs(offset):X}"


def _other_word(lines: list[str], index: int) -> tuple[int, bool] | None:
    """(the line with the other word of the double that `lines[index]` loads or stores, whether it can be done at
    `index` as well), when IDO scheduled other instructions between the two. A branch or a label between keeps them
    apart, unless the word is in that branch's delay slot (it runs on both ways); a store does not: the compiler put it inside one access to the double, so it touches something else."""
    first = _WORD.match(lines[index])
    if not first or first['reg'] not in _NUMBER:
        return None
    number = _NUMBER[first['reg']]
    together = not (index and _JUMP.match(lines[index - 1]))  # (nothing joins a delay slot)
    for at in range(index + 1, min(index + 1 + PAIR_WINDOW, len(lines))):
        if double_words(lines[index], lines[at]):
            return at, together
        between = _LINE.match(lines[at])
        in_slot = at + 1 < len(lines) and double_words(lines[index], lines[at + 1]) and between and not _LIKELY.match(
            between['op'])
        if not between or 'label' in between['op'] or _JUMP.match(lines[at]) and not in_slot:
            together = False
        if first['base'] in lines[at] or any(_NUMBER[found] | 1 == number | 1 for found in _REGISTER.findall(lines[at])):
            return None
    return None


def join_words(asm: str) -> str:
    """`asm` with a double's second word beside its first (m2c takes only neighbours for a double) and named from it
    (`%lo(D_80100000 + 0x4)`) where the split gave the word a symbol of its own: `pair_free` pairs two words by their
    symbol, and took the halves of such a double for a double and a single in one register pair. Two loads that must
    stay apart both name the first word: m2c reads the double at the address of the even register's word. Only
    registers that hold a double."""
    if 'wc1' not in asm or '%lo(' not in asm:
        return asm
    lines, doubles = asm.split('\n'), None
    for index in range(len(lines) - 1):
        found = _other_word(lines, index) if 'wc1' in lines[index] else None
        if not found:
            continue
        other, together = found
        symbol = double_words(lines[index], lines[other])
        one_symbol = len({_symbol_of(_WORD.match(lines[at])['sym']) for at in (index, other)}) == 1
        if symbol.startswith('.') or one_symbol and other == index + 1 or not together and 'swc1' in lines[index]:
            continue
        if doubles is None:
            doubles = _scan(asm)[1] | _word_pairs(asm)
        if _NUMBER[_WORD.match(lines[index])['reg']] & ~1 not in doubles:
            continue
        if together:
            word = lines[other]
            if _JUMP.match(lines[other - 1]):
                lines[other] = 'nop'
            else:
                del lines[other]
            lines.insert(index + 1, word)
            other = index + 1
        for at in (index, other):
            word = _WORD.match(lines[at])
            if _NUMBER[word['reg']] % 2 == 0 and not (together and one_symbol):
                name = next_word(symbol) if together else symbol
                lines[at] = lines[at].replace(f"%lo({word['sym']})", f'%lo({name})')
    return '\n'.join(lines)


def _symbol_of(reference: str) -> str:
    return re.split(r'[+-]', reference)[0].strip()


def _is_save(op: str, number: int, operands: list[str]) -> bool:
    """A callee-saved register stored to or loaded from the stack frame in the prologue or epilogue (`sdc1 $f20,
    0x20($sp)`): the whole register is kept, whatever the function holds in it, so it says nothing about a double
    or a single. Counting it made every saved register look like a double in use, and a function with a double in
    each had no free pair to rename into (5 of one game's functions kept `(second half of f64)`)."""
    return (op in _SINGLE_MOVES + _DOUBLE_MOVES and number >= 20 and bool(operands)
            and operands[-1].replace(' ', '').endswith('($sp)'))


def _scan(asm: str):
    """[line index] of floating-point instructions, the registers used as a double or as a single, and the even
    registers whose neighbour is the other half of a double (`_composed`)."""
    uses, doubles, singles, moves = [], set(), set(), []
    for index, line in enumerate(asm.splitlines()):
        match = _LINE.match(line)
        if not match:
            continue
        operands = _operands(match['rest'])
        floating = [o for o in operands if _REGISTER.fullmatch(o)]
        roles = _roles(match['op'], len(floating)) if floating else None
        if not roles:
            continue
        for register, role in zip(floating, roles):
            number = _NUMBER[_REGISTER.fullmatch(register)[1]]
            if _is_save(match['op'], number, operands):
                continue
            (doubles if role == 'd' else singles).add(number)
            if match['op'] in _SINGLE_MOVES:
                moves.append((index, match['op'], number, [o for o in operands if o != register]))
        uses.append(index)
    composed = _composed(moves)
    # only in a game that never puts a double in an odd register: there the two zeros are one double, not two floats
    if not any(number % 2 for number in doubles):
        composed |= _zero_pairs(moves) & doubles
    return uses, doubles, singles, composed


_COMPARE = 'c.'
_LIKELY = re.compile(r'b\w+l$')  # beql, bc1fl, ...: the delay slot runs only when the branch is taken
_NOT_LIKELY = {'bal'}


def _word_pairs(asm: str) -> set[int]:
    """Even registers that hold a double as two words, so the function is 32-bit code. Either a double instruction
    reads one after a word was last written to each of the pair (`mtc1`, `lwc1`), however far apart and in either
    order: in a 64-bit register file that read would be meaningless. Or both are stored to one double (`swc1`, the
    odd register at the lower address) and hold two loaded words, a double's result or a double argument, in a
    function that computes with no odd register."""
    found, stored, last, stores = set(), set(), dict.fromkeys((12, 13, 14, 15), 'argument'), []
    jumped = skipped = odd_single = False  # (the line is the delay slot of a jump, of a branch-likely)
    for index, line in enumerate(asm.splitlines()):
        match = _LINE.match(line)
        if not match or 'label' in match['op']:
            continue
        op, operands = match['op'], _operands(match['rest'])
        slot_of_jump, slot_of_likely = jumped, skipped
        jumped = op in ('j', 'jr', 'b')
        skipped = bool(_LIKELY.match(op)) and op not in _NOT_LIKELY
        floating = [_NUMBER[o[1:]] for o in operands if _REGISTER.fullmatch(o)]
        roles = _roles(op, len(floating)) if floating else None
        if roles:
            odd_single |= op not in _SINGLE_MOVES and any(number % 2 for number in floating)
            reads_all = op.startswith(_COMPARE) or op in ('swc1', 'sdc1', 'mfc1', 'dmfc1')
            reads = list(zip(floating, roles))[0 if reads_all else 1:]
            found |= {number for number, role in reads if role == 'd' and not number % 2
                      and last.get(number) == last.get(number + 1) == 'word'}
            if op == 'swc1' and _WORD.match(line) and last.get(floating[0]) == last.get(floating[0] ^ 1) in ('word', 'double', 'argument'):
                if any(index - at <= PAIR_WINDOW and double_words(earlier, line) for at, earlier in stores):
                    stored.add(floating[0] & ~1)
                stores.append((index, line))
            if not reads_all and not slot_of_likely:
                last[floating[0]] = 'word' if op in ('mtc1', 'lwc1') else 'double' if roles[0] == 'd' else 'single'
                if roles[0] == 'd':
                    last[floating[0] ^ 1] = 'double'
                stores = [(at, earlier) for at, earlier in stores if _WORD.match(earlier)['reg'] != operands[0][1:]]
        if slot_of_jump:  # nothing falls through: what comes next is reached from somewhere else
            last, stores = {}, []
    return found if odd_single else found | stored


def renamed_word(asm: str) -> bool:
    """Whether `pair_free` renamed registers of 32-bit code before it knew it by `_word_pairs`: m2c then printed 0.0,
    or a register nobody set, for a double whose two words are not adjacent."""
    return pair_free(asm, word_pairs=False) != asm and pair_free(asm) == asm


def pair_free(asm: str, *, word_pairs: bool = True) -> str:
    """`asm` with its doubles moved out of odd registers and away from a neighbour in use, or `asm` itself.

    32-bit code (`_word_pairs`) is never renamed: there an odd register is always the other half of the even one, and
    m2c follows both. IDO schedules other instructions between a constant's two words (`mtc1 $at, $f7; ...;
    mtc1 $zero, $f6`), and the high word, taken for a single, was renamed: the draft compared with 0.0 where the code
    compares with -2.0. `word_pairs=False`: without that, as drafts were made before (m2c_shared_hi.applies)."""
    uses, doubles, singles, composed = _scan(asm)
    if word_pairs and not any(number % 2 for number in doubles) and _word_pairs(asm):
        return asm
    # An odd register that holds a double, or a single beside a double that is not made of two singles, only
    # exists in a 64-bit register file; otherwise an odd register is half of the even one before it.
    clash = {n for n in doubles if n % 2 == 0 and n + 1 in singles and n not in composed}
    # Two singles loaded from adjacent words into adjacent registers that no double operation ever reads are two
    # values, not one double; m2c's pairing would fuse them into an f64 load and print its second half.
    fused = composed - doubles
    if not clash and not fused and not any(number % 2 for number in doubles):
        return asm
    used = doubles | singles
    mapping = {}
    reserved = set()
    for number in sorted(n for n in doubles if n % 2 == 0):
        mapping[number] = number
        reserved |= {number, number + 1}
    free = [p for p in _POOL if p not in used and p + 1 not in used and p not in _SPECIAL]
    saved = [p for p in free if p >= 20]  # a callee-saved register stays one (m2c skips its save and restore)
    pairs = iter(free)
    saved_pairs = iter(saved)
    candidates = [p for p in (*range(1, 32, 2), *range(2, 32, 2))
                  if p not in used and p ^ 1 not in used and p not in reserved and p ^ 1 not in reserved
                  and p not in _SPECIAL]
    singles_free = iter(p for p in candidates if p < 20)
    saved_singles = iter(p for p in candidates if p >= 20)

    def place(number: int, double: bool) -> bool:
        if double and number >= 20:
            taken = next(saved_pairs, None)
            while taken is not None and taken in reserved:
                taken = next(saved_pairs, None)
        else:
            # (a single kept in a callee-saved register stays in one: in a temporary, m2c reads it as unset after a call)
            taken = next(pairs, None) if double else next(saved_singles if number >= 20 else singles_free, None)
            while double and taken is not None and taken in reserved:
                taken = next(pairs, None)
        if taken is None:
            return False
        mapping[number] = taken
        if double:
            reserved.update({taken, taken + 1})
        return True

    for number in sorted(doubles | singles):
        if number in mapping:
            continue
        if number in doubles:
            if not place(number, True):
                return asm
        elif number % 2 and (number - 1 in fused or (number - 1 in reserved and number - 1 not in composed)):
            if not place(number, False):
                return asm
        else:
            mapping[number] = number
    lines = asm.splitlines()
    for index in uses:
        lines[index] = _REGISTER.sub(lambda m: f'$f{mapping.get(_NUMBER[m[1]], _NUMBER[m[1]])}', lines[index])
    return '\n'.join(lines) + ('\n' if asm.endswith('\n') else '')
