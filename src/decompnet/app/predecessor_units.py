"""A function's matched predecessors as compiler context, offered as permuter children when its target ends with the
dead epilogue IDO leaves after an infinite loop.

IDO still emits `lw $ra; addiu $sp; jr $ra; nop` after a `while (1)` loop's `b`, padded with nops so that epilogue
starts on a 32-byte boundary of the object's `.text` (docs/learnings/finding/ido-infinite-loop-epilogue-alignment.md).
Compiled alone, the function starts at offset 0 and gets the wrong number of nops, whatever its C. A 672-instruction
N64 fault-screen thread (ido-5.3 -O1) was exact in every instruction but four extra nops; with its three matched
predecessors in front (the first at 0 mod 32 of its address), the unit was byte-identical and the app's judge
accepted it through `predecessor_context.verified` (400 -> 0). No permuter step tried it: the predecessors' C is in
the project's database, out of the repair library's reach, so the lane lives here.

A second sign: IDO -O2 and -O3 know what a procedure compiled earlier in the same file touches. A function whose
static counts its loops was compiled alone with that static stored before a `jal` and loaded again after it; the target
did neither, because the callee stands before it in the file and never mentions the static. With the callee's matched C
in front the unit was exact (1975 -> 0 for a 1,065-instruction N64 function). `held_over_call` sees the extra access in
the diff, and the callee alone is offered first, then every matched function from it to the entry.

The sources are the predecessors' own matched C, never invented padding or stand-in functions. Joining several
matched files needs their file-scope declarations reconciled: a function prototyped differently in two of them (an
m2c `M2C_UNK f(M2C_UNK *, void *)` beside `void f()`) is declared once without a prototype, a prototype that
disagrees with a definition in the unit is dropped, and a typedef repeated by a later file is dropped when identical
or renamed in that file when it differs (typedef names never reach the object). A function a file declares as data
(m2c's `extern M2C_UNK func;` where its address is taken) is declared as that function: by the definition's header, or
by another file's prototype when the unit does not define it. A data symbol declared with two
different types (m2c's `M2C_UNK D;` in one file, `char D[];` or `u16 *D;` in another) is declared once, as its first
scalar declaration, and every other file keeps its own meaning by casts at each use: a read `((u16 *) D)`, an address
`((char (*)[]) &D)`, an array's decay `((char *) &D)`; an assignment's target stays plain (the store converts). Casts
of a value or an address, never `*(T *)&D`: IDO builds that address in a register (`lui; addiu; lw 0(..)`) where the
plain symbol is `lui; lw %lo(D)`, which made a matched predecessor 16 bytes longer.

Declarations that differ by `volatile` are no exception to cast away: `((volatile s32) D)` casts a value, so it is not a
volatile access, and a matched predecessor came out 8 bytes short. The unit declares the symbol without `volatile`; a
predecessor that declared it volatile has its closing `if (D != 0) { .. }` written as a guard return (IDO reads `D`
again after the label, as the volatile read did), and the entry, whose own C must keep its accesses, reads and writes it
through `*(volatile T *)&D`. The judge links every function of the unit, so a unit that guesses wrong is refused.

How many predecessors: the epilogue's padding is counted from the object's start, so the unit must start where the
file did: at the target epilogue's address mod 32 (0 unless the object was linked only 16-aligned). A 45-instruction thread entry starting at 28 mod 32 had its nearest 32-aligned matched
predecessor six functions back (behind a 2,688-byte fault thread); one to three predecessors all start at 16 mod 32 and
can never place it. The lane offers the units that start there first (up to `MAX_PREDECESSORS`, the judge's
`predecessor_context.MAX_FUNCTIONS` less the entry), then the nearest one to three.
"""
import re

from ..forks.csource import _blank, find

FAMILY = 'matched_predecessor_context'
MAX_PREDECESSORS = 15  # predecessor_context.MAX_FUNCTIONS counts the entry too
NEAREST = 3            # units offered whatever their start's alignment
MAX_SOURCE = 96 * 1024

_EPILOGUE = re.compile(r'^(?:lw|ld|lwc1|ldc1|addiu|daddiu)$')
_BRANCH = re.compile(r'^(?:b|j)$')
_IDENT = r'[A-Za-z_]\w*'


def _mnemonics(asm):
    out = []
    for line in (asm or '').splitlines():
        line = re.sub(r'/\*.*?\*/', '', line).split('#', 1)[0].strip()
        if not line or line.endswith(':') or line.startswith(('.', 'glabel', 'endlabel', 'nonmatching')):
            continue
        out.append(line.split()[0])
    return out


def dead_epilogue(asm):
    """Whether the target ends `b <loop>; <slot>; <restores>; jr $ra; nop`: an epilogue only padding can place."""
    return epilogue_at(asm) is not None


def epilogue_at(asm):
    """The instruction index where that dead epilogue starts, or None."""
    ops = _mnemonics(asm)
    if len(ops) < 5 or ops[-2] != 'jr':
        return None
    at = len(ops) - 3
    while at >= 0 and _EPILOGUE.match(ops[at]):
        at -= 1
    if at == len(ops) - 3:
        return None
    # A branch's delay slot that reads as a restore was taken with them: the epilogue starts after it.
    start = at + 2 if at >= 0 and _BRANCH.match(ops[at]) else at + 1
    # The padding nops before the restores (a thread entry's target keeps one) and the branch's delay slot: a nop
    # slot is skipped with them, a filled one sits right after the unconditional branch.
    while at >= 0 and ops[at] == 'nop':
        at -= 1
    if at >= 0 and (_BRANCH.match(ops[at]) or (at >= 1 and _BRANCH.match(ops[at - 1]))):
        return start
    return None


def predecessors(net, proj, fn):
    """Up to three matched functions that end exactly where the next one (and finally `fn`) starts, nearest last.
    Their database units may differ (a predecessor imported from a local source is filed under its own); contiguous
    addresses are what places the entry, and the judge's `predecessor_context.verified` re-checks the real proof."""
    if dict(proj).get('arch') != 'mips' or fn['vram'] is None:
        return []
    store = net.project_store(proj['id'])
    rows = store.all('SELECT name,vram,size,status,matched_source FROM functions WHERE project_id=? AND vram<? '
                     'AND vram>=? ORDER BY vram DESC LIMIT ?', proj['id'], fn['vram'], fn['vram'] - 0x4000,
                     MAX_PREDECESSORS + 4)
    chain, start = [], fn['vram']
    for row in rows:
        if row['vram'] + row['size'] != start or row['status'] != 'matched' or not row['matched_source']:
            break
        chain.insert(0, dict(row))
        start = row['vram']
        if len(chain) == MAX_PREDECESSORS:
            break
    return chain


def _top_level(text):
    """(start, end, kind, name, normalised text) of each file-scope declaration or definition in `text`."""
    clean = _blank(text)
    out, depth, start, i = [], 0, 0, 0
    while i < len(clean):
        ch = clean[i]
        if ch == '#' and depth == 0 and (i == 0 or clean[i - 1] == '\n'):
            end = clean.find('\n', i)
            end = len(clean) if end < 0 else end
            while end > i and clean[end - 1] == '\\' and end < len(clean):
                end = clean.find('\n', end + 1)
                end = len(clean) if end < 0 else end
            i = start = min(end + 1, len(clean))
            continue
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                head = clean[start:i + 1]
                if not re.match(r'\s*(?:typedef|struct|union|enum)\b', head):
                    hit = re.search(r'(' + _IDENT + r')\s*\([^()]*\)\s*\{', head)
                    if hit:
                        out.append((start, i + 1, 'definition', hit[1], ' '.join(head[:hit.end() - 1].split())))
                        start = i + 1
        elif ch == ';' and depth == 0:
            part = clean[start:i + 1]
            words = ' '.join(part.split())
            typedef = re.match(r'typedef\b.*?(' + _IDENT + r')\s*(?:\[[^\]]*\]\s*)*;$', words)
            proto = re.search(r'(' + _IDENT + r')\s*\([^()]*\)\s*;$', words)
            data = re.match(r'extern\b.*?(' + _IDENT + r')\s*(?:\[[^\]]*\]\s*)*;$', words)
            if typedef:
                out.append((start, i + 1, 'typedef', typedef[1], words))
            elif proto and '=' not in words:
                out.append((start, i + 1, 'prototype', proto[1], words))
            elif data:
                out.append((start, i + 1, 'data', data[1], words))
            start = i + 1
        i += 1
    return out


def _return_type(words, name):
    head = words.split(name + '(', 1)[0].split(name + ' (', 1)[0]
    head = re.sub(r'\bextern\b', '', head).strip()
    return head or 'int'


def _rename(text, old, new):
    return re.sub(r'\b' + re.escape(old) + r'\b', new, text)


def _declarator(words, name):
    return re.sub(r'\b(?:extern|static)\b', '', words).strip().removesuffix(';').strip()


def _is_array(words, name):
    return bool(re.search(r'\b' + re.escape(name) + r'\s*\[', words))


_NARROW_WIDTH = {
    's8': 8, 'u8': 8, 'char': 8, 'signed char': 8, 'unsigned char': 8,
    's16': 16, 'u16': 16, 'short': 16, 'signed short': 16, 'unsigned short': 16,
}


def _narrow_int_width(words, name):
    decl = _declarator(words, name)
    if '*' in decl or '[' in decl:
        return None
    head = re.sub(r'\b' + re.escape(name) + r'\b', '', decl, count=1)
    head = ' '.join(w for w in head.split() if w not in ('const', 'volatile'))
    return _NARROW_WIDTH.get(head)


def _object_volatile(words, name):
    """Whether the declaration makes the symbol itself volatile (a pointer to or array of volatile keeps it in the
    pointer type a cast writes, so those are left as they are)."""
    decl = _declarator(words, name)
    return bool(re.search(r'\bvolatile\b', decl)) and '*' not in decl and '[' not in decl


def _unqualified(words, name):
    words = words.removeprefix('extern ').strip()
    return re.sub(r'\bvolatile\s+', '', words) if _object_volatile(words, name) else words


def _volatile_uses(text, name, words):
    """`text` with each use of `name` as a volatile access of the type `words` declares it with."""
    kind = re.sub(r'\b' + re.escape(name) + r'\b', '', _declarator(words, name), count=1).strip().removesuffix(';')
    access = f'(*({kind.strip()} *) &{name})'
    for hit in reversed(list(re.finditer(r'(?<![\w.>])' + re.escape(name) + r'\b', _blank(text)))):
        text = text[:hit.start()] + access + text[hit.end():]
    return text


def _closing_brace(clean, opening):
    depth = 0
    for at in range(opening, len(clean)):
        depth += {'{': 1, '}': -1}.get(clean[at], 0)
        if depth == 0:
            return at
    return None


def _guard_returns(text, name):
    """`text` with the closing `if (name != 0) { BODY }` of each void function written `if (name == 0) { return; }
    { BODY }`."""
    for start, end, kind, function, words in reversed(_top_level(text)):
        if kind != 'definition' or _return_type(words, function).removeprefix('static ') != 'void':
            continue
        clean = _blank(text[start:end])
        last = clean.rfind('}')
        condition = r'\bif\s*\(\s*' + re.escape(name) + r'\s*(?:!=\s*0\s*)?\)\s*(?=\{)'
        for hit in re.finditer(condition, clean):
            before = clean[:hit.start()]
            close = _closing_brace(clean, hit.end())
            if (before.count('{') - before.count('}') != 1 or not before.rstrip().endswith((';', '{', '}'))
                    or close is None or clean[close + 1:last].strip()):
                continue
            text = text[:start + hit.start()] + f'if ({name} == 0) {{ return; }}\n    ' + text[start + hit.end():]
            break
    return text


def _is_read(text, after, name):
    """Whether `text[after:]` reads `name` (as opposed to only assigning to it)."""
    clean = _blank(text[after:])
    for hit in re.finditer(r'(?<![\w.>])' + re.escape(name) + r'\b', clean):
        start, end = hit.span()
        before = clean[:start].rstrip()
        after_tok = clean[end:].lstrip()
        if (not (before.endswith('&') and not before.endswith('&&'))
                and not before.endswith(('++', '--'))
                and re.match(r'=(?!=)', after_tok)):
            continue
        return True
    return False


def _retyped_uses(text, name, words):
    """`text` with each use of data symbol `name` cast to the type `words` declares it with (see the docstring)."""
    decl = _declarator(words, name)
    pointer = re.sub(r'\b' + re.escape(name) + r'\b', '(*)', decl, count=1)          # T (*)... : &name
    if _is_array(words, name):
        value = re.sub(r'\b' + re.escape(name) + r'\s*\[[^\]]*\]', '(*)', decl, count=1)   # element pointer
        read = f'(({value}) &{name})'
    else:
        read = f'(({re.sub(chr(92) + "b" + re.escape(name) + chr(92) + "b", "", decl, count=1).strip()}) {name})'
    clean = _blank(text)
    edits = []
    for hit in re.finditer(r'(?<![\w.>])' + re.escape(name) + r'\b', clean):
        start, end = hit.span()
        before = clean[:start].rstrip()
        after = clean[end:].lstrip()
        if before.endswith('&') and not before.endswith('&&'):
            amp = len(before) - 1
            edits.append((amp, end, f'(({pointer}) &{name})'))
        elif (re.match(r'(?:[-+*/%&|^]|<<|>>)?=(?!=)|\+\+|--', after) or before.endswith(('++', '--'))):
            if _is_array(words, name):
                return None
            continue   # an assignment's target: the store converts to the declared type
        else:
            edits.append((start, end, read))
    for start, end, replacement in sorted(edits, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text


def unit(sources, entry):
    """One translation unit of `sources` (the predecessors' matched C, then the entry's candidate), or None."""
    parsed = [(text, _top_level(text)) for text in sources]
    defined = {}   # name -> (unit index, normalised header)
    protos, data = {}, {}
    for index, (_, items) in enumerate(parsed):
        for _, _, kind, name, words in items:
            if kind == 'definition':
                defined[name] = (index, words.removeprefix('static '))
            elif kind == 'prototype':
                protos.setdefault(name, set()).add(words.removeprefix('extern ').strip())
            elif kind == 'data':
                data.setdefault(name, set()).add(words.removeprefix('extern ').strip())
    if entry not in defined:
        return None
    # A name that is a function anywhere is never a data symbol to retype.
    data = {name: kinds for name, kinds in data.items() if name not in defined and name not in protos}
    # One declaration per data symbol: the first scalar one (an array's decay and address cast back exactly).
    # For same-width narrow integers (s8/u8, s16/u16), prefer a declaration from a file that actually reads the
    # symbol over one that only writes it: `sb`/`sh` is identical for signed and unsigned, whereas casting a read
    # `((u8) s8_var)` makes IDO emit `lb; andi` instead of `lbu` (+4 bytes, shifting the entry's epilogue padding).
    canonical, canonical_read = {}, {}
    for text, items in parsed:
        for _, end, kind, name, words in items:
            if kind == 'data' and len(data.get(name, ())) > 1:
                own = _unqualified(words, name)
                reads = _is_read(text, end, name)
                if name not in canonical:
                    canonical[name] = own
                    canonical_read[name] = reads
                elif _is_array(canonical[name], name) and not _is_array(own, name):
                    canonical[name] = own
                    canonical_read[name] = reads
                elif canonical[name] == own:
                    canonical_read[name] = canonical_read[name] or reads
                else:
                    w = _narrow_int_width(canonical[name], name)
                    if w is not None and w == _narrow_int_width(own, name) and not canonical_read[name] and reads:
                        canonical[name] = own
                        canonical_read[name] = True
    out, declared, typedefs = [], set(), {}
    for index, (text, items) in enumerate(parsed):
        edits, renames, retyped, volatiles = [], [], {}, {}
        for start, end, kind, name, words in items:
            if kind == 'data' and name in canonical and words.removeprefix('extern ').strip() != canonical[name]:
                edits.append((start, end, f'extern {canonical[name]}'))
                if _object_volatile(words.removeprefix('extern ').strip(), name):
                    volatiles[name] = words
                if _unqualified(words, name) != canonical[name]:
                    retyped[name] = _unqualified(words, name)
            elif kind == 'data' and name in protos and name not in defined:
                edits.append((start, end, sorted(protos[name])[0].removesuffix(';') + ';' if len(protos[name]) == 1
                              else f'{_return_type(min(protos[name]), name)} {name}();'))
            elif kind in ('prototype', 'data') and name in defined:
                at, header = defined[name]
                # From the definition's own file on, the definition declares it; an earlier file that prototypes it
                # otherwise (a fault thread's `void f(u32, char *, void *);` before `void f(s32, s32, u8 *) {`) takes the
                # definition's header, which IDO would otherwise refuse as a redeclaration.
                if kind == 'data' or header != words.removeprefix('extern ').removesuffix(';').strip():
                    edits.append((start, end, '' if at <= index else header + ';'))
            elif kind == 'prototype' and len(protos[name]) > 1:
                edits.append((start, end, '' if name in declared else f'{_return_type(words, name)} {name}();'))
                declared.add(name)
            elif kind == 'typedef' and name in typedefs:
                if typedefs[name] == words:
                    edits.append((start, end, ''))
                else:
                    renames.append(name)
            elif kind == 'typedef':
                typedefs[name] = words
        for start, end, replacement in sorted(edits, reverse=True):
            span = text[start:end]
            lead = span[:len(span) - len(span.lstrip())]   # keep the line break before a removed declaration
            text = text[:start] + lead + replacement + text[end:]
        for name in renames:
            text = _rename(text, name, f'{name}_u{index}')
        entry_file = index == len(parsed) - 1
        for name in [*retyped, *(name for name in volatiles if name not in retyped)]:
            head = text.index(f'extern {canonical[name]}') + len(f'extern {canonical[name]}')
            if name in volatiles and entry_file:
                body = _volatile_uses(text[head:], name, volatiles[name])
            else:
                body = _guard_returns(text[head:], name) if name in volatiles else text[head:]
                if name in retyped:
                    body = _retyped_uses(body, name, retyped[name])
            if body is None:
                return None
            text = text[:head] + body
        out.append(text)
    text = '\n'.join(out)
    return text if len(text.encode()) <= MAX_SOURCE else None


def _sources(rows):
    """The rows' matched C, without a source whose every function a later one defines again: a predecessor matched
    with its own predecessors in front (a fault thread's unit) already holds theirs."""
    texts = [row['matched_source'] for row in rows]
    names = [{name for _, _, kind, name, _ in _top_level(text) if kind == 'definition'} for text in texts]
    return [text for index, text in enumerate(texts)
            if not names[index] or not names[index] <= set().union(*names[index + 1:])]


_ACCESS = re.compile(r'^(?:sw|lw|sh|lh|lhu|sb|lb|lbu)\b.*%lo\(([A-Za-z_]\w*)')
AROUND = 5  # rows either side of a `jal` where a store before it or a load after it stands


def held_over_call(rows) -> bool:
    """Whether the diff shows our code storing or loading a global next to a `jal` where the target does not."""
    calls = [at for at, row in enumerate(rows) if row[2].startswith('jal')]
    for at, (mark, target, ours) in enumerate(rows):
        hit = _ACCESS.match(ours)
        if (hit and mark.strip() and f'%lo({hit[1]}' not in target
                and any(abs(at - call) <= AROUND for call in calls)):
            return True
    return False


def called_before(net, proj, fn, asm):
    """The matched functions shortly before `fn` that it `jal`s, nearest first."""
    if dict(proj).get('arch') != 'mips' or fn['vram'] is None:
        return []
    called = set(re.findall(r'\bjal\s+([A-Za-z_]\w*)', asm or ''))
    rows = net.project_store(proj['id']).all(
        "SELECT name,vram,size,status,matched_source FROM functions WHERE project_id=? AND vram<? AND vram>=? "
        "ORDER BY vram DESC", proj['id'], fn['vram'], fn['vram'] - 0x4000)
    return [dict(row) for row in rows if row['name'] in called and row['status'] == 'matched' and row['matched_source']]


def _callee_units(net, proj, fn, source, asm, rows):
    """Units for `held_over_call`: each called predecessor alone, then every matched function from it to the entry."""
    from ..project import compiler_for
    if not held_over_call(rows):
        return []
    own = compiler_for(net.cfg(proj), fn['vram'], fn)
    flags = own.get('flags') or []
    flags = flags.split() if isinstance(flags, str) else flags
    if not str(own.get('toolchain') or '').startswith('ido-') or not {'-O2', '-O3'} & set(flags):
        return []
    callees = called_before(net, proj, fn, asm)[:NEAREST]
    if not callees:
        return []
    between = net.project_store(proj['id']).all(
        "SELECT name,vram,size,status,matched_source FROM functions WHERE project_id=? AND vram<? AND vram>=? "
        "AND status='matched' AND matched_source IS NOT NULL ORDER BY vram", proj['id'], fn['vram'], callees[-1]['vram'])
    groups = []
    for callee in callees:
        groups.append([callee])
        groups.append([dict(row) for row in between if row['vram'] >= callee['vram']][-MAX_PREDECESSORS:])
    return [unit(_sources(group) + [source], fn['name']) for group in groups]


_MULTIPLY = re.compile(r'mul\.[sd]$')


def leading_multiply(net, proj, fn, asm) -> bool:
    """Whether the target starts with a float multiply built by a GNU assembler (not IDO's). KMC's gas puts the
    VR4300 workaround's `nop` before a `mul.s` whose previous instruction it does not know, which is only the first of
    an object: a function compiled alone gets one its original file, with a function in front, never had."""
    from ..project import compiler_for
    ops = _mnemonics(asm)
    if not ops or not _MULTIPLY.match(ops[0]) or dict(proj).get('arch') != 'mips' or fn['vram'] is None:
        return False
    own = compiler_for(net.cfg(proj), fn['vram'], fn)
    return not own.get('cmd') and not str(own.get('toolchain') or '').startswith('ido-')


def nearest_predecessor(net, proj, fn):
    """The function ending where `fn` starts, with its matched C or else its saved best (only the assembler's view of
    its last instruction matters here, not its bytes), or None."""
    rows = net.project_store(proj['id']).all(
        'SELECT name,vram,size,status,matched_source,best_source FROM functions WHERE project_id=? AND vram<? '
        'AND vram>=? ORDER BY vram DESC LIMIT ?', proj['id'], fn['vram'], fn['vram'] - 0x4000, 1)
    if not rows or rows[0]['vram'] + rows[0]['size'] != fn['vram']:
        return None
    row = dict(rows[0])
    text = row.get('matched_source') or row.get('best_source')
    return {**row, 'matched_source': text} if text and find(text, row['name']) else None


def _placed(net, proj, fn, asm):
    """The predecessors before a dead epilogue, as (chain, counts): how many of the nearest to put in front, those that
    start the unit where the file started first."""
    end = epilogue_at(asm)
    chain = predecessors(net, proj, fn) if end is not None else []
    phase = (fn['vram'] + 4 * end) % 32 if chain else 0
    aligned = [count for count in range(1, len(chain) + 1) if chain[-count]['vram'] % 32 == phase]
    return chain, aligned + [count for count in range(1, min(len(chain), NEAREST) + 1) if count not in aligned]


def profiled(net, proj, fn, source, asm):
    """[(unit, profile)]: the units before a dead epilogue that hold a predecessor matched under a profile of its own,
    with that profile. A predecessor is linked exact with the entry, so under the entry's profile such a unit can never
    be. Two threads of an N64 game (43 and 61 instructions) stood at 100 and 140 under the project's ido-7.1 behind two
    functions matched only under ido-5.3, and were exact under it. A unit whose predecessors have two profiles other
    than the entry's says nothing about its file, so it is left out."""
    from ..project import compiler_for
    from .similar_matches import codegen_key
    if not find(source, fn['name']) or epilogue_at(asm) is None:
        return []

    def flags_of(profile):
        flags = profile.get('flags') or []
        return flags.split() if isinstance(flags, str) else list(flags)

    def key(profile):  # (two of those threads' neighbours were saved with `-woff`, which only silences warnings, and two without)
        return codegen_key({**profile, 'flags': flags_of(profile)})
    cfg = net.cfg(proj)
    own = compiler_for(cfg, fn['vram'], fn)
    if own.get('cmd'):
        return []
    chain, counts = _placed(net, proj, fn, asm)
    profiles = [compiler_for(cfg, row['vram'], row) for row in chain]
    out = []
    for count in counts:
        others = {key(profile): profile for profile in profiles[-count:] if key(profile) != key(own)}
        if len(others) != 1:
            continue
        (other,) = others.values()  # (the nearest predecessor's, of those that compile alike)
        if text := unit(_sources(chain[-count:]) + [source], fn['name']):
            out.append((text, {'toolchain': other['toolchain'], 'flags': flags_of(other)}))
    return out


def variants(net, proj, fn, source, asm, rows=()):
    """[(family, unit)] with matched predecessors in front of `source`: a called one where the diff `rows` show a global
    saved over its call, the nearest (matched or not) before a leading float multiply (leading_multiply), and the last
    one, two and three before a dead epilogue. `asm` is the target's text
    (repair_asm.current)."""
    if not find(source, fn['name']):
        return []
    out, seen = [], set()

    def add(text):
        if text and text not in seen:
            seen.add(text)
            out.append((FAMILY, text))
    for text in _callee_units(net, proj, fn, source, asm, rows):
        add(text)
    # A 15-instruction vector length of an N64 game (KMC GCC 2.7.2) was one leading `nop` off alone and exact with its
    # neighbour's C in front, though that neighbour was still open.
    if leading_multiply(net, proj, fn, asm) and (before := nearest_predecessor(net, proj, fn)):
        add(unit([before['matched_source'], source], fn['name']))
    chain, counts = _placed(net, proj, fn, asm)
    for count in counts:
        add(unit(_sources(chain[-count:]) + [source], fn['name']))
    return out
