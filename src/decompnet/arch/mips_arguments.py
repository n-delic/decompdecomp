"""Whether a MIPS candidate takes or passes its integer arguments one or more registers off from the target.

Compares the code's words, not its text: two versions that differ only in which argument register they name mean an
argument is missing or extra before it. Any other difference, and any case where the register may no longer hold the
argument, gives no evidence.
"""

INSTRUCTION_BYTES = 4
MAX_CODE_BYTES = 32768
ARGUMENT_REGISTERS = range(4, 8)  # $a0-$a3

# opcodes (an instruction word's top six bits)
SPECIAL, REGIMM, J, JAL, LUI = 0, 1, 2, 3, 15
BRANCHES = {4, 5, 6, 7}  # beq bne blez bgtz
STORES = {40, 41, 43}  # sb sh sw
LOADS_AND_ARITHMETIC = {8, 9, 10, 11, 12, 13, 14, 32, 33, 35, 36, 37}  # addi to xori; lb lh lw lbu lhu
IMMEDIATE = LOADS_AND_ARITHMETIC | STORES
FLOAT_MEMORY = {49, 53, 57, 61}  # lwc1 ldc1 swc1 sdc1: they write no integer register
# functions of SPECIAL (its low six bits)
FUNCTION_MASK = 0x3F
JUMPS_BY_REGISTER = {8, 9}  # jr jalr
TRAPS = {12, 13}  # syscall break
COPIES = {0x21, 0x25}  # addu or: what a register move is written with
JR_RA = 0x03E00008

# the shifts of an instruction's register fields
RS, RT, RD = 21, 16, 11
REGISTER_MASK = 0x1F

MAX_WRAPPER_INSTRUCTIONS = 64  # an argument passed on is only followed in a small function around one call
SETUP_WINDOW = 8  # how many instructions before the call may set its arguments up
MAX_DIFFERENCES = 4  # as many as there are argument registers


def _field(word: int, shift: int) -> int:
    return word >> shift & REGISTER_MASK


def _differs_only_in(before: int, after: int, shift: int) -> bool:
    others = ~(REGISTER_MASK << shift)
    return before & others == after & others


def _differing_register(before: int, after: int) -> tuple[str, int] | None:
    """(whether the argument is "incoming" or "outgoing", the field that names it), or None."""
    opcode = before >> 26
    copies = opcode == SPECIAL and before & FUNCTION_MASK in COPIES
    if opcode in LOADS_AND_ARITHMETIC and _differs_only_in(before, after, RT):
        return "outgoing", RT
    if copies and _differs_only_in(before, after, RD):
        return "outgoing", RD
    if opcode in IMMEDIATE and _differs_only_in(before, after, RS):
        return "incoming", RS
    if copies and not _field(before, RT) and _differs_only_in(before, after, RS):
        return "incoming", RS
    if copies and not _field(before, RS) and _differs_only_in(before, after, RT):
        return "incoming", RT
    return None


def _still_incoming(words: list[int], at: int, registers: tuple[int, int]) -> bool:
    """Whether both registers still hold what the caller passed at instruction `at`: nothing before it calls,
    branches or writes either."""
    for i, word in enumerate(words[:at]):
        opcode, function = word >> 26, word & FUNCTION_MASK
        if i == at - 1 and at == len(words) - 1 and word == JR_RA:
            continue  # jr $ra runs its delay slot before returning
        if opcode in {REGIMM, J, JAL} | BRANCHES or opcode == SPECIAL and function in JUMPS_BY_REGISTER | TRAPS:
            return False
        if opcode == SPECIAL:
            written = _field(word, RD)
        elif opcode in LOADS_AND_ARITHMETIC | {LUI}:
            written = _field(word, RT)
        elif opcode in STORES | FLOAT_MEMORY:
            written = None
        else:
            return False
        if written in registers:
            return False
    return True


def _sets_up_the_call(words: list[int], at: int) -> bool:
    """Whether instruction `at` sets an argument of the only call of a small function without branches."""
    calls = [i for i, word in enumerate(words) if word >> 26 in (J, JAL)]
    return (len(words) <= MAX_WRAPPER_INSTRUCTIONS and len(calls) == 1
            and calls[0] - SETUP_WINDOW <= at <= calls[0] + 1  # (+ 1: the call's delay slot)
            and not any(word >> 26 in {REGIMM} | BRANCHES for word in words))


def evidence(candidate: bytes, target: bytes, relocated, big_endian: bool) -> tuple[str, int, set[int]] | None:
    """("incoming" or "outgoing", how many registers further on the target's are, the candidate's argument positions),
    when every difference between the two is that same shift. `relocated`: offsets whose fields the link fills in."""
    if not candidate or len(candidate) > MAX_CODE_BYTES or len(candidate) != len(target) or len(candidate) % INSTRUCTION_BYTES:
        return None
    order = "big" if big_endian else "little"
    before, after = ([int.from_bytes(code[i:i + INSTRUCTION_BYTES], order)
                      for i in range(0, len(code), INSTRUCTION_BYTES)] for code in (candidate, target))
    differences = []
    for i, (mine, wanted) in enumerate(zip(before, after)):
        if mine == wanted:
            continue
        if i * INSTRUCTION_BYTES in relocated:
            if mine >> 26 != wanted >> 26:
                return None
            continue
        if (found := _differing_register(mine, wanted)) is None:
            return None
        kind, field = found
        old, new = _field(mine, field), _field(wanted, field)
        if old not in ARGUMENT_REGISTERS or new not in ARGUMENT_REGISTERS or new <= old:
            return None
        if not (_still_incoming(before, i, (old, new)) if kind == "incoming" else _sets_up_the_call(before, i)):
            return None
        differences.append((kind, new - old, old - ARGUMENT_REGISTERS.start))
    if not differences or len(differences) > MAX_DIFFERENCES or len({(kind, shift) for kind, shift, _ in differences}) != 1:
        return None
    kind, shift, _ = differences[0]
    return kind, shift, {position for _, _, position in differences}
