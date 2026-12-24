"""Where a MIPS function's branches go: its basic blocks, and the register dependencies inside each.

Reads instruction text (the ROM judge's rows, splat's assembly, objdiff's rows as advice.py rewrites them), one
instruction a line. The return-path and search readers share its instruction groups and its reading of a branch's
destination. A form it can't place declines the whole function: a wrong block count misleads an agent, no block count
only leaves it where it was. These are search hints, never a verdict on a match.
"""

import re

CONDITIONAL = frozenset("beq bne beqz bnez bgtz blez bltz bgez beql bnel beqzl bnezl bgtzl blezl bltzl bgezl "
                        "bc1t bc1f bc1tl bc1fl".split())
CALLS = frozenset("jal jalr bal bgezal bltzal bgezall bltzall".split())
JUMPS = frozenset(("b", "j", "jr"))
TRANSFERS = CONDITIONAL | CALLS | JUMPS  # each runs the instruction after it, its delay slot, before it lands
LOADS = frozenset("lb lbu lh lhu lw lwu ld lwc1 ldc1 lui li la".split())
STORES = frozenset("sb sh sw sd swc1 sdc1".split())
ALU = frozenset("move addu addiu add subu sub slt sltu slti sltiu and andi or ori xor xori nor sll sllv srl srlv sra "
                "srav dsll dsrl dsra mfhi mflo negu neg not".split())
TRAPS = frozenset("eret deret syscall teq tne tge tlt".split())  # control leaves in ways no edge here describes
UNREADABLE = TRAPS | {"break", "invalid"}

INSTRUCTION_BYTES = 4
MAX_INSTRUCTIONS = 8192
LEAVES = "leaves"  # a jump to another function: a tail call, with no edge inside this one

_REGISTER = re.compile(r"\$(\w+)")
_NUMBER = re.compile(r"0x[0-9a-fA-F]+|\d+")
# scoring's own labels (`.L18`, from the function's start) and splat's (`.L80001018`, an address; an overlay's has its
# ROM offset after it)
_LABEL = re.compile(r"\.L([0-9a-fA-F]+)(?:_[0-9a-fA-F]+)?")
_SYMBOL_OFFSET = re.compile(r"([A-Za-z_][\w$.]*)\+0x([0-9a-fA-F]+)")
_SYMBOL = re.compile(r"[A-Za-z_][\w$.]*")


def opcode(text: str) -> str:
    return text.split(None, 1)[0] if text.strip() else ""


def registers(text: str) -> list[str]:
    """The registers an instruction names, in order, without their dollar."""
    return _REGISTER.findall(text)


def destination(text: str, function: str | None = None, start: int = 0) -> int | str | None:
    """Where a branch goes: a byte offset from the function's start (`start` is its address in this text), LEAVES for
    a tail call to another function, or None when the text doesn't say.

    A PlayStation or KMC GCC jumps inside a function with `j` and a relocation, which the ROM judge's rows show as the
    function's own name with the offset dropped (`j func_80001000`) and objdiff as `j func_80001000+0x48`. So the bare
    name of `function` isn't a tail call, and without knowing `function` no symbol is."""
    operand = text.partition(" ")[2].rsplit(",", 1)[-1].strip()
    if _NUMBER.fullmatch(operand):
        return int(operand, 16 if operand.startswith("0x") else 10) - start
    if label := _LABEL.fullmatch(operand):
        return int(label[1], 16) - start
    if function is None or opcode(text) != "j":
        return None
    if (inside := _SYMBOL_OFFSET.fullmatch(operand)) and inside[1] == function:
        return int(inside[2], 16)
    return LEAVES if _SYMBOL.fullmatch(operand) and operand != function else None


def destination_index(text: str, count: int, function: str | None = None, start: int = 0) -> int | str | None:
    """destination() as the number of an instruction among the function's `count`; None outside them too."""
    offset = destination(text, function, start)
    if offset is None or offset == LEAVES:
        return offset
    index, misaligned = divmod(offset, INSTRUCTION_BYTES)
    return index if not misaligned and 0 <= index < count else None


def read(targets: list[str], function: str | None = None, start: int = 0) -> dict | None:
    """The function's blocks (`block_for`: each instruction's, by its first; `successors`: each block's) and the
    register `dependencies` inside them, (defined at, read at, register); None when any part of it can't be placed."""
    count = len(targets)
    if not targets or count > MAX_INSTRUCTIONS:
        return None
    leaders, delay_slots = {0}, set()
    edges: dict[int, int | None] = {}  # a transfer -> the instruction it goes to, None for one that leaves
    for i, text in enumerate(targets):
        op = opcode(text)
        if not op or op.startswith(".") or op in UNREADABLE or (op[0] in "bj" and op not in TRANSFERS):
            return None
        if op not in TRANSFERS:
            continue
        if i + 1 >= count or i in delay_slots:
            return None
        if op == "jr" and registers(text) != ["ra"]:
            return None  # a jump table's targets start blocks this text doesn't name
        delay_slots.add(i + 1)
        if i + 2 < count:
            leaders.add(i + 2)
        edges[i] = None
        if op != "jr" and op not in CALLS:
            goes = destination_index(text, count, function, start)
            if goes is None:
                return None
            if goes != LEAVES:
                edges[i] = goes
                leaders.add(goes)
    if leaders & delay_slots:
        return None  # an incoming edge into a delay slot needs a richer graph
    starts = sorted(leaders)
    block_for, successors, dependencies = [], {}, []
    for first, end in zip(starts, [*starts[1:], count]):
        block_for += [first] * (end - first)
        last = end - 2  # a block that ends in a transfer ends with its delay slot
        falls_through = last not in edges or opcode(targets[last]) in CONDITIONAL | CALLS
        out = {edges[last]} if edges.get(last) is not None else set()
        if falls_through and end < count:
            out.add(end)
        successors[str(first)] = sorted(out)
        dependencies += _dependencies(targets, first, end)
    return {"block_for": block_for, "successors": successors, "dependencies": dependencies}


def _dependencies(targets: list[str], first: int, end: int) -> list[tuple[int, int, str]]:
    """The registers read in [first, end) after an instruction there wrote them. A call, or an instruction whose
    registers aren't known here, may write any: what was written before it is forgotten."""
    found, written_at = [], {}
    for i in range(first, end):
        op, regs = opcode(targets[i]), registers(targets[i])
        if op == "nop":
            continue
        if op in LOADS | ALU and regs:
            written, used = regs[0], regs[1:]
        elif op in STORES | CONDITIONAL | JUMPS:
            written, used = None, regs
        else:
            written_at.clear()
            continue
        found += [(written_at[register], i, register) for register in used if register in written_at]
        if written not in (None, "zero"):
            written_at[written] = i
    return found
