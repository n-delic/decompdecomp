"""Whether a MIPS function without branches ends with a value it put in $v0 itself. A hint, never a C return type."""

from . import mips_regions as flow

RETURN_REGISTER = "v0"
_WRITES = flow.ALU | flow.LOADS | {"mfc1", "dmfc1", "cfc1"}
_KEEPS = flow.STORES | {"jr", "nop", "mtc1", "dmtc1", "ctc1"}
_COPIES = {"move", "addu", "or", "addiu"}  # what compilers copy or adjust a value into $v0 with
_NOT_VALUES = {"zero", "ra", "sp", RETURN_REGISTER}


def result(targets: list[str]) -> dict | None:
    """{"loaded": whether the value comes from a load}, or None when no such value reaches the one return. A load may
    only have left a scratch value there, so its reader is told to look at the callers."""
    if not targets or len(targets) > flow.MAX_INSTRUCTIONS:
        return None
    last, returns = None, 0  # the last (opcode, registers) to write $v0
    for i, text in enumerate(targets):
        op, regs = flow.opcode(text), flow.registers(text)
        if not op or op in flow.CONDITIONAL or op in {"j", "b", "jalr"}:
            return None
        if op == "jr":
            if regs != ["ra"] or i != len(targets) - 2:
                return None
            returns += 1
        if op in flow.CALLS:
            last = None
        elif op in _WRITES:
            if regs[:1] == [RETURN_REGISTER]:
                # in a call's delay slot it's written before the call, which may write it again
                last = None if i and flow.opcode(targets[i - 1]) in flow.CALLS else (op, regs)
        elif op not in _KEEPS:
            last = None  # an unknown instruction may write $v0 without naming it
    if returns != 1 or not last:
        return None
    op, regs = last
    if op == "lw":
        return {"loaded": True}
    copies_a_value = (op in _COPIES and len(regs) >= 2 and regs[1] not in _NOT_VALUES
                      and (len(regs) != 3 or regs[2] == "zero"))
    return {"loaded": False} if copies_a_value else None
