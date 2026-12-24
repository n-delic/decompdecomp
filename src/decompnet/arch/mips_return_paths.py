"""Which instruction last wrote $v0 on each path to a MIPS function's returns, delay slots included.

Register state only: a function returning void leaves scratch values in $v0 too, so this never says what the C returns.
"""

from collections import deque

from . import mips_regions as flow

MAX_STATES = 4096  # (instruction, definition) pairs walked before giving up on a function with too many paths
RETURN_REGISTER = "v0"
UNKNOWN = -1  # $v0 as the caller left it, or as a call or an instruction this doesn't read may have
_WRITES = flow.ALU | flow.LOADS | {"mfc1", "cfc1"}
_KEEPS = flow.TRANSFERS | flow.STORES | {"nop", "mtc1", "mult", "multu", "div", "divu", "mthi", "mtlo"}
_PLAIN_CALLS = {"jal", "jalr", "bal"}  # the others call only when a condition holds


def graph(targets: list[str], function: str | None = None, start: int = 0) -> dict[int, int | str] | None:
    """Each branch's and jump's destination (an instruction's number, or flow.LEAVES for a tail call), or None when
    the paths can't be followed."""
    if not targets or len(targets) > flow.MAX_INSTRUCTIONS:
        return None
    destinations, delay_slots = {}, set()
    for i, text in enumerate(targets):
        op = flow.opcode(text)
        if (not op or op in flow.TRAPS or op in flow.CALLS - _PLAIN_CALLS
                or op[0] in "bj" and op not in flow.TRANSFERS | {"break"}):
            return None
        if op == "jr" and flow.registers(text) != ["ra"]:
            return None
        if op not in flow.TRANSFERS:
            continue
        if i + 1 >= len(targets):
            return None
        delay_slots.add(i + 1)
        if op in flow.CONDITIONAL | {"b", "j"}:
            goes = flow.destination_index(text, len(targets), function, start)
            if goes is None:
                return None
            destinations[i] = goes
    if set(destinations.values()) & delay_slots:
        return None
    if any(flow.opcode(targets[i]) in flow.TRANSFERS | {"break"} for i in delay_slots):
        return None
    return destinations


def transfer(origin: int, text: str, index: int) -> int:
    """What defines $v0 after instruction `index`, `origin` having defined it before."""
    op = flow.opcode(text)
    if op in _WRITES:
        return index if flow.registers(text)[:1] == [RETURN_REGISTER] else origin
    return origin if op in _KEEPS else UNKNOWN


def read(targets: list[str], function: str | None = None, start: int = 0) -> dict | None:
    """`exits`: each `jr $ra` a path reaches, with the instructions whose value $v0 may hold there (UNKNOWN among
    them); `tail_calls`: how many jumps to another function a path reaches, whose returns aren't here. None when the
    paths can't be followed or none returns."""
    destinations = graph(targets, function, start)
    if destinations is None:
        return None
    queue, seen = deque([(0, UNKNOWN)]), set()
    exits: dict[int, set[int]] = {}
    tail_calls = set()
    while queue:
        position, origin = queue.popleft()
        if (position, origin) in seen:
            continue
        seen.add((position, origin))
        if len(seen) > MAX_STATES or position >= len(targets):
            return None
        op = flow.opcode(targets[position])
        if op == "break":
            continue  # it traps: not a path to a return
        if op not in flow.TRANSFERS:
            queue.append((position + 1, transfer(origin, targets[position], position)))
            continue
        delayed = transfer(origin, targets[position + 1], position + 1)
        after = position + 2
        if op == "jr":
            exits.setdefault(position, set()).add(delayed)
        elif op in flow.CALLS:
            queue.append((after, UNKNOWN))
        elif destinations[position] == flow.LEAVES:
            tail_calls.add(position)
        else:
            queue.append((destinations[position], delayed))
            if op in flow.CONDITIONAL:
                # a branch-likely that isn't taken skips its delay slot
                queue.append((after, origin if op.endswith("l") else delayed))
    if not exits:
        return None
    return {"exits": [{"instruction": i, "definitions": sorted(found), "ambiguous": len(found) > 1}
                      for i, found in sorted(exits.items())],
            "tail_calls": len(tail_calls)}
