"""The words a function's float and double constants hold, for the library's float_literal_global and double_literal_global.

m2c names a float constant the compiler put in its literal pool by its address (`extern f32 D_8000930C;`), and the
fix is the literal itself (`500.0f`): decomprepair.float_literal_global writes it, but the value is game data the C
cannot show. This reads it, read only, from the ROM: for each symbol the target's code loads with `lwc1` through `$at`
(`%lo`, GCC's literal-pool load) or `$gp` (`%gp_rel`), the 32-bit word at its address in the game's byte order, only when
- the symbol is referred to by this function alone (the cross-references of every function's relocations): a literal
  belongs to one function's pool, while a global another function reads or writes is a variable;
- the word is a plausible float literal (the library's `literal`: normal, finite, not zero, magnitude 2**-32..2**32,
  so a pointer or a small integer is never offered).
A symbol loaded with `ldc1` the same way is a double: its eight bytes are read and handed to decomprepair's
double_literal_global (the same plausibility test: a normal finite double, not zero, magnitude 2**-64..2**64). So is a
double IDO -mips1 loads as two `lwc1`, `%lo(S)` and `%lo(S + 0x4)` (`_split_doubles`), and a
symbol GAS's `li.d` loads into a pair of general registers, `lui $at, %hi(S)` then `lw $s4, %lo(S)($at)` and `lw $s5,
%lo(S+4)($at)` (a double a loop keeps in saved registers across its calls; a global read into a pair goes through its own
destination registers, and an indexed table read has an `addu $at` between). A raw `lui $at` / `lwc1` pair of an overlay linked without its KSEG0 bit names its pool word by address (`raw_loads`). A symbol loaded both ways is not a constant. Every MIPS ROM console with a float unit reaches it the same way (the N64, the PS2, the PSP); the PS1 has no float unit
and no `lwc1`, so nothing is found there. Project-mode games read their constants from their own source, and the other
processors (PowerPC's `lfs` from the small data, x86's `fld`) have no reader yet: ROADMAP.md."""
import re
import struct

LIMIT = 256  # symbols per function (a 3,047-instruction N64 renderer loads 109 pool constants; the library combines them all)
_LOAD = re.compile(r'\b(lwc1|ldc1)\s+\$\w+\s*,\s*%(?:lo\(\s*([A-Za-z_]\w*)\s*\)\s*\(\s*\$at\s*\)|gp_rel\(\s*([A-Za-z_]\w*)\s*\)\s*\(\s*\$gp\s*\))')


_WORD_LOAD = re.compile(r'lwc1\s+\$\w+\s*,\s*%lo\(\s*([A-Za-z_]\w*)\s*(\+\s*(?:0x)?4\s*)?\)\s*\(\s*\$at\s*\)')
_LUI_SYMBOL = re.compile(r'lui\s+\$at\s*,\s*%hi\(\s*([A-Za-z_]\w*)\s*\)')
_PAIR = re.compile(r'lw\s+\$\w+\s*,\s*%lo\(\s*([A-Za-z_]\w*)\s*\)\s*\(\s*\$at\s*\)')
_SECOND = re.compile(r'lw\s+\$\w+\s*,\s*%lo\([^)]*\)\s*\(\s*\$at\s*\)')


_LUI_AT = re.compile(r'lui\s+\$at\s*,\s*(-?(?:0x[0-9A-Fa-f]+|\d+))\s*$')
_RAW = re.compile(r'(lwc1|ldc1|\w+)\s+[^,]+,\s*(-?(?:0x[0-9A-Fa-f]+|\d+))\(\$at\)\s*$')


def raw_loads(asm: str) -> dict[str, int]:
    """{automatic name: bytes loaded} for pool constants an N64 overlay linked without its KSEG0 bit loads as raw numbers,
    `lui $at, 0x21` then `lwc1 $f0, -0x1C2C($at)` (no symbol, so no `%lo`): the name is the address the pair makes
    (`D_0020E3D4`), as the library's raw_float_loads reads it. An address the code also reaches any other way through
    `$at` (a store, a word load, `addiu`) is a variable and left out, as the library does."""
    high = None
    sizes: dict[str, int] = {}
    for _, code in ((0, re.sub(r'/\*.*?\*/', ' ', line).strip()) for line in (asm or '').splitlines()):
        if not code or code.endswith(':'):
            continue
        lui = _LUI_AT.match(code)
        if lui:
            high = (int(lui[1], 0) & 0xFFFF) << 16
            continue
        raw = _RAW.match(code) if high is not None else None
        if raw is None:
            continue
        name = f"D_{(high + int(raw[2], 0)) & 0xFFFFFFFF:08X}"
        size = 4 if raw[1] == 'lwc1' else 8 if raw[1] == 'ldc1' else 0
        if sizes.setdefault(name, size) != size:
            sizes[name] = 0
    return {name: size for name, size in sizes.items() if size}


def _second_word(name: str) -> str | None:
    """The automatic name of the word four bytes into `name`."""
    return f'D_{int(name[2:], 16) + 4:08X}' if re.fullmatch(r'D_[0-9A-F]{8}', name) else None


def _split_doubles(codes: list[str]) -> list[tuple[str, int]]:
    """[(symbol, line)] of the doubles -mips1 loads as two `lwc1`, having no `ldc1`: `%lo(S)` and `%lo(S + 0x4)`, in either
    order and with other instructions between them. A listing may also name the second word `D_<S+4>`, and the one `lui`
    of the pair after it: then no `lui` names S, which tells the pair from two floats side by side."""
    low: dict[str, int] = {}
    offsets = set()
    for at, code in enumerate(codes):
        word = _WORD_LOAD.match(code)
        if word:
            if word[2]:
                offsets.add(word[1])
            else:
                low.setdefault(word[1], at)
    high = {m[1] for code in codes for m in [_LUI_SYMBOL.match(code)] if m}
    return [(name, at) for name, at in low.items()
            if name in offsets or (_second_word(name) in low and _second_word(name) in high and name not in high)]


def loads(asm: str) -> dict[str, int]:
    """{symbol: bytes loaded (4 for lwc1, 8 for ldc1 or a `lui $at; lw; lw` register pair)} for the symbols `asm` loads the
    way a literal is loaded, in order of first use; a symbol loaded at both widths is left out."""
    found: list[tuple[int, str, int]] = []
    for match in _LOAD.finditer(asm or ''):
        found.append((match.start(), match[2] or match[3], 4 if match[1] == 'lwc1' else 8))
    lines = [(m.start(), re.sub(r'/\*.*?\*/', ' ', m[0]).strip()) for m in re.finditer(r'[^\n]+', asm or '')]
    lines = [(at, code) for at, code in lines if code and not code.endswith(':')]
    for (_, high), (at, first), (_, second) in zip(lines, lines[1:], lines[2:]):
        pair = _PAIR.match(first)
        if pair and re.match(r'lui\s+\$at\s*,\s*%hi\(\s*' + pair[1] + r'\s*\)', high) and _SECOND.match(second):
            found.append((at, pair[1], 8))
    for name, at in _split_doubles([code for _, code in lines]):
        found = [entry for entry in found if entry[1] not in (name, _second_word(name))] + [(lines[at][0], name, 8)]
    out: dict[str, int] = {}
    for _, name, size in sorted(found):
        if out.setdefault(name, size) != size:
            out[name] = 0
    for name, size in raw_loads(asm).items():
        out.setdefault(name, size)
    return {name: size for name, size in list(out.items())[:LIMIT] if size}


def candidates(asm: str) -> list[str]:
    """The symbols `asm` loads as floats or doubles the way a literal is loaded, in order of first use."""
    return list(loads(asm))


def plausible(word: int, size: int = 4) -> bool:
    try:
        if size == 8:
            from decomprepair.double_literal_global import literal
        else:
            from decomprepair.float_literal_global import literal
    except ImportError:  # (a library older than the family)
        return False
    return literal(word) is not None


def read(net, proj, fn) -> dict[str, int]:
    """{symbol: word} for the float constants of `fn` (module docstring); {} when there are none or no way to read.
    Asked at every step of a search, so kept per function and assembly text (a few hundred entries at most)."""
    try:
        names = tuple(loads(dict(fn).get('asm') or '').items())
        if not names:
            return {}
        cache = net.__dict__.setdefault('_float_literal_words', {})
        key = (proj['id'], fn['name'], fn['vram'], names)
    except Exception:  # (a row without its assembly or address: no words, never a failed search)
        return {}
    if key not in cache:
        if len(cache) > 512:
            cache.clear()
        cache[key] = _read(net, proj, fn, names)
    return dict(cache[key])


def _read(net, proj, fn, names):
    try:
        if not net.is_rom(proj) or proj['arch'] != 'mips':
            return {}
        symbols = net.symbols(proj['id'])
        references = net.xrefs(proj)
        used_by = references['used_by']
        used_by_ids = references.get('used_by_ids')
        reader = net.reader(proj, fn)
        endian = '>' if net.cfg(proj).get('big_endian', True) else '<'
    except Exception:  # (a project without its ROM or symbols: no words, never a failed draft)
        return {}
    out = {}
    for name, size in names:
        # An automatic name (D_800042C0) may have no symbol: data the import never listed, its address in its name.
        address = symbols.resolve(name)
        if not isinstance(address, int) and re.fullmatch(r'D_[0-9A-F]{8}', name):
            address = int(name[2:], 16)  # a raw pool address (raw_loads): the name is the address
        if not isinstance(address, int) or used_by.get(address, set()) - {fn['vram']}:
            continue
        if used_by_ids is not None and used_by_ids.get(address, set()) - {fn['id']}:
            continue  # another bank may have the same runtime address
        try:
            data = reader(address, size)
        except Exception:  # (an address several overlays cover: no guess)
            continue
        if data is None or len(data) != size:
            continue
        word = struct.unpack(endian + ('I' if size == 4 else 'Q'), bytes(data))[0]
        if plausible(word, size):
            out[name] = word
    return out
