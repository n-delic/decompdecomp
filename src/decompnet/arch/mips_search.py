"""What a MIPS diff's mismatches have in common: registers swapped in a chain, a branch that goes elsewhere, a change in
a delay slot. Clues for the next compile; they never say which source change is right."""

import re

from . import mips_regions as flow

MAX_ROWS = 16384
MAX_CHAINS = 4
MAX_CHAIN_LENGTH = 8  # registers; a longer one is allocation gone another way altogether
CHAIN_ROWS = range(2, 17)  # one row alone shows no chain; past sixteen, unrelated swaps read as one

_REGISTER = re.compile(r"\$[A-Za-z0-9]+\b")
# those a compiler allocates: a chain through $sp or $ra isn't an allocation difference
_ALLOCATED = {f"${kind}{n}" for kind, count in (("v", 2), ("a", 4), ("t", 10), ("s", 8)) for n in range(count)}
_BRANCHES = flow.CONDITIONAL | {"b", "j"}
# the markers that make a delay slot worth a look. Not "r" and "s": a register or stack-offset difference has its own
# line, and every frame difference puts an "s" after `jr $ra`
_DELAY_SLOT_MARKERS = frozenset("oi<>|")


def read(rows, function: str | None = None) -> dict:
    """{"register_chains": [[register, ...]], "branch_target": bool, "delay_slot": bool} of a scored diff's rows."""
    if (not rows or len(rows) > MAX_ROWS or any(not isinstance(row, (list, tuple)) or len(row) != 3
            or any(not isinstance(cell, str) for cell in row) for row in rows)):
        return {"register_chains": [], "branch_target": False, "delay_slot": False}
    return {"register_chains": _register_chains(rows), "branch_target": _branches_part(rows, function),
            "delay_slot": _delay_slot_changed(rows)}


def _delay_slot_changed(rows) -> bool:
    for side in (1, 2):
        previous = ""
        for row in rows:
            if not row[side].strip():
                continue
            if row[0] in _DELAY_SLOT_MARKERS and previous in flow.TRANSFERS:
                return True
            previous = flow.opcode(row[side])
    return False


def _branches_part(rows, function: str | None) -> bool:
    """Whether two paired branches go to different places. Only a diff that pairs every instruction can say: one
    missing or extra moves the offsets after it though no branch goes anywhere else, and where it stands among equal
    neighbours is the diff's guess."""
    if not all(row[side].strip() for row in rows for side in (1, 2)):
        return False
    for marker, target, candidate in rows:
        if marker == " " or flow.opcode(target) not in _BRANCHES or flow.opcode(candidate) not in _BRANCHES:
            continue
        wanted, found = (flow.destination_index(text, len(rows), function) for text in (target, candidate))
        if wanted is None or found is None:
            continue
        if wanted != found or wanted == flow.LEAVES and target.split()[-1] != candidate.split()[-1]:
            return True
    return False


def _register_chains(rows) -> list[list[str]]:
    chains, run = [], []
    for row in [*rows, (" ", "", "")]:  # (the last closes a run that reaches the end)
        if row[0] == "r":
            run.append(row)
            continue
        chains += [chain for chain in _chains_of(run) if chain not in chains]
        run = []
    return chains[:MAX_CHAINS]


def _chains_of(run) -> list[list[str]]:
    """The chains ($t0 is $t1 in yours, $t1 is $t2...) in consecutive register-only rows, when every row agrees on
    one renaming; a swap that comes back to its start isn't one."""
    if len(run) not in CHAIN_ROWS:
        return []
    renamed, renamed_from = {}, {}
    for _, target, candidate in run:
        if _REGISTER.sub("$reg", target) != _REGISTER.sub("$reg", candidate):
            return []
        for old, new in zip(_REGISTER.findall(target), _REGISTER.findall(candidate)):
            if old == new:
                continue
            if (old not in _ALLOCATED or new not in _ALLOCATED or renamed.get(old, new) != new
                    or renamed_from.get(new, old) != old):
                return []
            renamed[old], renamed_from[new] = new, old
    chains = []
    for first in sorted(renamed.keys() - renamed_from.keys()):
        chain = [first]
        while chain[-1] in renamed and len(chain) <= MAX_CHAIN_LENGTH:
            chain.append(renamed[chain[-1]])
        if len(chain) <= MAX_CHAIN_LENGTH:
            chains.append(chain)
    return chains
