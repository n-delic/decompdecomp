"""IDO profiles whose C front end tables a four-case switch, probed with the C that names only the table's cases.

Stock IDO's `cfe` makes a jump table only from five cases; a game's own IDO tabled four (the `ido-5.3-tables4` and
`ido-6.0-tables4` profiles: docs/learnings/finding/ido-four-case-switch-never-a-jump-table.md and
ido53-four-case-switch-needs-ido53-tables4.md). Both are per-function profiles (`automatic=False`), so neither compiler
detection nor the profile sweep ever tried them, and three functions of one IDO game sat at 150-305 for hours with only
the table's size wrong: `sltiu $at, r, 5` where the target has `sltiu $at, r, 4`. Their saved C carried a fifth label
that forced a table under stock IDO (an empty trailing `case 5: break;`, a `case 6:` stacked on `default:`), and
neither change scores alone: the profile with five labels still tables five, and four labels under stock IDO make no
table at all. So they are probed together: each tables4 profile with the saved C, and with each child of the library's
repairs that drop such a label (`switch_empty_case_beyond_table`, a JSON rule; `default_alias_label_reset`).
150 -> 0 and 160 -> 0 on two of them, 305 -> 0 on the third with an unrolled loop rerolled.
"""
from __future__ import annotations

import re

TABLES4 = ('ido-5.3-tables4', 'ido-6.0-tables4')
DROP_RULE = 'rule:switch_empty_case_beyond_table'
_GUARD = re.compile(r'\bsltiu\s+\$at,\s*(\$\w+),\s*(?:0x)?4\s*$')
_JUMP = re.compile(r'\bjr\s+(\$\w+)\s*$')
REACH = 8  # instructions from the guard to the `jr` through the table (beqz, sll, lui, addu, lw, jr: 6 in IDO's)


def four_case_table(asm: str) -> bool:
    """Whether the target dispatches through a jump table of four entries: `sltiu $at, r, 4` and, a few instructions
    later, a `jr` through a register other than `$ra`."""
    lines = [line for line in (asm or '').splitlines() if line.strip() and not line.lstrip().startswith(('.', 'glabel'))]
    for index, line in enumerate(lines):
        if _GUARD.search(line):
            for later in lines[index + 1:index + 1 + REACH]:
                if (jump := _JUMP.search(later)) and jump.group(1) != '$ra':
                    return True
    return False


def profiles(own: dict) -> list[dict]:
    """The tables4 profiles at the function's own flags, the one sharing its IDO version first; none for a compiler
    that isn't IDO or already tables four cases."""
    toolchain = own.get('toolchain') or ''
    if not toolchain.startswith('ido-') or toolchain in TABLES4:
        return []
    ordered = sorted(TABLES4, key=lambda tid: not toolchain.startswith(tid.removesuffix('-tables4')))
    return [{'toolchain': tid, 'flags': list(own.get('flags') or ())} for tid in ordered]


def children(source: str, name: str, asm: str) -> list[str]:
    """The saved C with a label the four-entry table doesn't cover dropped: the library's empty final case
    (when the pinned library ships that rule) and its labels stacked on `default:`."""
    out: list[str] = []
    try:
        from . import library_registry
        if any(repair.module == DROP_RULE for repair in library_registry.everything()):
            out += [child for _, child in library_registry.run_rule(DROP_RULE, source=source, name=name, asm=asm)]
    except Exception:  # noqa: BLE001 - no built library: the other children (and the saved C) are still probed
        pass
    try:
        from decomprepair import default_alias_label_reset
        out += [child for _, child in default_alias_label_reset.variants(source, name)]
    except Exception:  # noqa: BLE001 - an older library without it
        pass
    return list(dict.fromkeys(child for child in out if child and child != source))


def pairs(proj, fn, own: dict) -> list[tuple[dict, str]]:
    """[(profile, C)] to probe for `fn`: each installed tables4 profile with each child, then with the saved C, when
    the target has a four-entry jump table and the function's compiler is another IDO. MIPS ROM projects only."""
    from .deep_profile_sweep import _ready
    row = dict(fn)
    asm, source = row.get('asm') or '', row.get('best_source') or ''
    if dict(proj).get('arch') != 'mips' or not source or not four_case_table(asm):
        return []
    chosen = [profile for profile in profiles(own) if _ready(profile['toolchain'])]
    if not chosen:
        return []
    texts = [*children(source, row.get('name') or '', asm), source]
    return [(profile, text) for profile in chosen for text in texts]
