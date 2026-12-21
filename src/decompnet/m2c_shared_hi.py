"""One `lui` shared by the accesses of several symbols, given to m2c as accesses that name their own symbol.

A compiler (or IDO's assembler, for two globals in one aligned 8-byte unit) that knows two globals sit in one 64 KB
page can load the high half once and reach both:

    lui $at, %hi(D_80100000)
    sw  $a0, %lo(D_80100000)($at)
    sw  $a1, %lo(D_80100004)($at)

m2c reads the base register as the `lui`'s symbol and drops the second `%lo` symbol, so the draft stores (or loads)
`D_80100000` twice: a wrong program, not only a bad score, and no search can find the second address again. An N64 boot
routine that copies a 16-byte block to address 0 drafted all four word stores into the first word, and every attempt
that started from the draft inherited that. Each such access is written `%gp_rel(D_80100004)($gp)` here, m2c's form
for a global reached without a `lui`: one instruction for one, so no register another instruction still needs is
overwritten (`$at` often holds a comparison or a constant) and a delay slot stays one instruction long.
"""
import re

from . import m2c_fp64

_PREFIX = r"(?P<prefix>\s*(?:/\*.*?\*/\s*)?)"
_LUI = re.compile(_PREFIX + r"lui\s+(?P<reg>\$\w+),\s*%hi\((?P<sym>[^()]+)\)\s*$")
_USE = re.compile(_PREFIX + r"(?P<op>(?:l[bhw]u?|l[dw]c1|l[dq]|l[wd][lr]|s[bhwdq]|s[dw]c1|s[wd][lr])\s+\$\w+,\s*)"
                  r"%lo\((?P<sym>[^()]+)\)\((?P<reg>\$\w+)\)\s*$")
_ADDRESS = re.compile(_PREFIX + r"(?P<op>addiu\s+\$\w+,\s*)(?P<reg>\$\w+),\s*%lo\((?P<sym>[^()]+)\)\s*$")
_BRANCH = re.compile(_PREFIX + r"(?P<op>j|b[a-z0-9]*)\s+(?:[^#]*[,\s])?(?P<target>[.\w]+)\s*$")
_RETURN = re.compile(_PREFIX + r"jr\b")
_LABEL = re.compile(r"\s*(?:/\*.*?\*/\s*)?(?:(?:[a-z]*label)\s+)?(?P<label>[.\w]+):?\s*$")
_WRITES = re.compile(_PREFIX + r"(?!s[bhwdq]\b|s[dw]c1|s[wd][lr]\b|b|j|[mc]tc|d?mult|d?div)[a-z][\w.]*\s+(?P<reg>\$\w+)\b"
                     r"(?P<rest>.*)")
_AT = ("$at", "$1")
_INDEXED = object()  # a high half with an index added: its accesses are not the plain symbol's


def _symbol(text: str) -> str:
    return re.split(r"[+-]", text)[0].strip()


def _rewrite(asm: str, paired: bool) -> tuple[str, set[str]]:
    """(`asm` with each access through another symbol's `lui` naming its own, the base registers of those accesses).
    `paired`: the floats are the N64's, where two words in an even register and the odd one after it are one double."""
    if "%lo(" not in asm:
        return asm, set()
    lines = asm.split("\n")
    held: dict[str, object] = {}  # register -> the symbol whose high half it was last loaded with
    arriving: dict[str, dict[str, object]] = {}  # label -> what the branches to it held
    low_words: dict[int, str] = {}  # the lines of a double's two words -> its symbol, the word at the lower address
    branch = None  # the branch whose delay slot is next
    shared: set[str] = set()
    for i, line in enumerate(lines):
        use = _USE.match(line)
        hit = use or _ADDRESS.match(line)
        if use and paired and i not in low_words and i + 1 < len(lines) and "wc1" in use["op"] and (
                double := m2c_fp64.double_words(line, lines[i + 1])):
            low_words[i] = low_words[i + 1] = double
        if hit and isinstance(high := held.get(hit["reg"]), str):
            # m2c reads a double from its lower word's operand alone, and only when both words have one base register
            symbol = low_words.get(i, hit["sym"])
            offset_through_at = hit["reg"] in _AT and _symbol(high) == _symbol(symbol)
            own = hit["sym"]
            if own.startswith("."):  # a local label the split gave to data is no name in C
                own = f"{symbol} + 0x{m2c_fp64.WORD_BYTES:X}"
            if high != symbol and not offset_through_at and not symbol.startswith("."):
                reference = f"%gp_rel({own})"
                lines[i] = (f"{hit['prefix']}{hit['op']}{reference}($gp)" if use
                            else f"{hit['prefix']}{hit['op']}$gp, {reference}")
                shared.add(hit["reg"])
        if lui := _LUI.match(line):
            held[lui["reg"]] = lui["sym"]
        elif written := _WRITES.match(line):
            register = written["reg"]
            added = "addu" in line and re.search(re.escape(register) + r"\b", written["rest"])
            if added and register in held:
                held[register] = _INDEXED
            else:
                held.pop(register, None)
        elif (label := _LABEL.match(line)) and label["label"] in arriving:
            held = arriving[label["label"]] | held
        if branch is not None and line.strip():  # the slot ran: what it leaves is what the branch's target gets
            if branch["op"] != "jr":
                arriving.setdefault(branch["target"], {}).update(held)
            if branch["op"] in ("j", "b", "jr"):
                held = {}  # nothing falls through
            branch = None
        elif jump := _BRANCH.match(line):
            branch = jump.groupdict()
        elif _RETURN.match(line):
            branch = {"op": "jr"}
    return ("\n".join(lines) if shared else asm), shared


def split(asm: str, paired: bool = True) -> str:
    """`asm` with every access through another symbol's `lui` naming its own symbol, or `asm` itself. Two offsets
    from one symbol through `$at` stay: nearly all are the two words of a double, which m2c reads itself."""
    return _rewrite(asm, paired)[0]


def applies(asm: str, target: str) -> bool:
    """Whether a draft made before `$at` (and, off the N64, any register) was read this way named a wrong global:
    only those drafts are made again (engine/briefs.py, `_draft_plan`)."""
    n64 = target.startswith("mips-")
    if n64 and (joined := m2c_fp64.join_words(asm)) != asm:
        moved = [line.partition("%lo")[0] for line in joined.split("\n")] != [
            line.partition("%lo")[0] for line in asm.split("\n")]
        if moved or m2c_fp64.pair_free(asm) != asm:  # (else m2c already read both words as one double)
            return True
    shared = _rewrite(asm, n64)[1]
    return bool(shared.intersection(_AT) if n64 else shared)
