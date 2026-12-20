"""A function's matched predecessors as compiler context, offered as permuter children when its target ends with the
dead epilogue IDO leaves after an infinite loop.

IDO still emits `lw $ra; addiu $sp; jr $ra; nop` after a `while (1)` loop's `b`, padded with nops so that epilogue
starts on a 32-byte boundary of the object's `.text` (docs/learnings/finding/ido-infinite-loop-epilogue-alignment.md).
Compiled alone, the function starts at offset 0 and gets the wrong number of nops, whatever its C. A 672-instruction
N64 fault-screen thread (ido-5.3 -O1) was exact in every instruction but four extra nops; with its three matched
predecessors in front (the first at 0 mod 32 of its address), the unit was byte-identical and the app's judge
accepted it through `predecessor_context.verified` (400 -> 0). No permuter step tried it: the predecessors' C is in
the project's database, out of the repair library's reach, so the lane lives here.

The sources are the predecessors' own matched C, never invented padding or stand-in functions. Joining several
matched files needs their file-scope declarations reconciled: a function prototyped differently in two of them (an
m2c `M2C_UNK f(M2C_UNK *, void *)` beside `void f()`) is declared once without a prototype, a prototype that
disagrees with a definition in the unit is dropped, and a typedef repeated by a later file is dropped when identical
or renamed in that file when it differs (typedef names never reach the object). A data symbol declared with two
different types can't be reconciled without changing what the code means: that unit is not offered.
"""
import re

from ..forks.csource import _blank, find

FAMILY = 'matched_predecessor_context'
MAX_PREDECESSORS = 3   # predecessor_context.MAX_FUNCTIONS counts the entry too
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
    ops = _mnemonics(asm)
    if len(ops) < 5 or ops[-2] != 'jr':
        return False
    at = len(ops) - 3
    while at >= 0 and _EPILOGUE.match(ops[at]):
        at -= 1
    # ops[at] is the delay slot of the instruction before it, which must be an unconditional branch.
    return at >= 1 and at < len(ops) - 3 and bool(_BRANCH.match(ops[at - 1]))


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
    if entry not in defined or any(len(kinds) > 1 for kinds in data.values()):
        return None   # (one data symbol with two types: no spelling keeps both files' meaning)
    out, declared, typedefs = [], set(), {}
    for index, (text, items) in enumerate(parsed):
        edits, renames = [], []
        for start, end, kind, name, words in items:
            if kind == 'prototype' and name in defined:
                at, header = defined[name]
                # From the definition's own file on, the definition declares it; an earlier file keeps its own.
                if at <= index and header != words.removeprefix('extern ').removesuffix(';').strip():
                    edits.append((start, end, ''))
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
        out.append(text)
    text = '\n'.join(out)
    return text if len(text.encode()) <= MAX_SOURCE else None


def variants(net, proj, fn, source, asm):
    """[(family, unit)] with the last one, two and three matched predecessors in front of `source`; `asm` is the
    target's text (repair_asm.current)."""
    if not dead_epilogue(asm) or not find(source, fn['name']):
        return []
    chain = predecessors(net, proj, fn)
    out = []
    for count in range(1, len(chain) + 1):
        text = unit([row['matched_source'] for row in chain[-count:]] + [source], fn['name'])
        if text:
            out.append((FAMILY, text))
    return out
