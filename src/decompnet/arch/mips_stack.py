"""How a MIPS candidate's stack frame differs from the target's, from the scored diff's rows."""

import re

NUMBER = r"-?0x[0-9a-fA-F]+|-?\d+"
_FRAME = re.compile(rf"addiu\s+\$sp,\s*\$sp,\s*({NUMBER})$")
_SAVED_SLOT = re.compile(r"((?:sw|lw|sdc1|ldc1)\s+\$\w+,\s*)(0x[0-9a-fA-F]+|\d+)\(\$sp\)$")
_SLOT = re.compile(rf"(\w+)\s+(\$\w+),\s*({NUMBER})\(\$sp\)$")
_CALLEE_SAVED = {"$ra", "$fp", "$s8", "$gp", *(f"$s{n}" for n in range(8))}
# a frame grows by whole 8-byte slots; more than four and it's another local (an array, a struct), not a spill or two
FRAME_DELTAS = {8, 16, 24, 32}
MIN_FRAME_ROWS = 4  # the frame made and dropped, and a register saved and restored
PROLOGUE_INSTRUCTIONS = 32  # how far from either end a register's slot still counts as its save or restore


def _number(text):
    return int(text, 16 if "0x" in text.lower() else 10)


def frame_growth(rows):
    """How many bytes larger the target's frame is, when that alone explains every difference: the saved registers
    moved by the same amount and nothing else changed. Else None."""
    changed = [row for row in rows or [] if row[0] != " "]
    if len(changed) < MIN_FRAME_ROWS or any(row[0] != "s" for row in changed):
        return None
    adjustments, slots = [], []
    for _, target, candidate in changed:
        a, b = _FRAME.fullmatch(target), _FRAME.fullmatch(candidate)
        if a and b:
            adjustments.append((_number(a[1]), _number(b[1])))
        else:
            slots.append((_SAVED_SLOT.fullmatch(target), _SAVED_SLOT.fullmatch(candidate)))
    if len(adjustments) != 2:
        return None
    (target_made, candidate_made), dropped = adjustments
    if target_made >= 0 or candidate_made >= 0 or dropped != (-target_made, -candidate_made):
        return None
    delta = candidate_made - target_made
    if delta not in FRAME_DELTAS:
        return None
    same_shift = all(a and b and a[1] == b[1] and _number(a[2]) - _number(b[2]) == delta for a, b in slots)
    return delta if same_shift else None


def layout(rows):
    """Both frames' sizes, and the stack slots the two versions use alike: the registers' saves apart from the
    others. The size of an object on the stack isn't in the code, so none is given."""
    target_frame = candidate_frame = None
    saves, locals_ = [], []
    target_count = sum(bool(row[1]) for row in rows)
    index = 0
    for _, target, candidate in rows:
        a, b = _FRAME.fullmatch(target), _FRAME.fullmatch(candidate)
        if a and b and _number(a[1]) < 0 and _number(b[1]) < 0:
            target_frame, candidate_frame = -_number(a[1]), -_number(b[1])
        a, b = _SLOT.fullmatch(target), _SLOT.fullmatch(candidate)
        if a and b and (a[1], a[2]) == (b[1], b[2]):
            record = {"register": a[2], "target": _number(a[3]), "candidate": _number(b[3]),
                      "delta": _number(a[3]) - _number(b[3])}
            near_an_end = index < PROLOGUE_INSTRUCTIONS or index >= target_count - PROLOGUE_INSTRUCTIONS
            (saves if a[2] in _CALLEE_SAVED and near_an_end else locals_).append(record)
        index += bool(target)
    known = target_frame is not None and candidate_frame is not None
    return {"target_frame": target_frame, "candidate_frame": candidate_frame,
            "frame_delta": target_frame - candidate_frame if known else None,
            "saved_slots": saves, "local_operands": locals_,
            "saved_deltas": sorted({r["delta"] for r in saves}), "local_deltas": sorted({r["delta"] for r in locals_})}
