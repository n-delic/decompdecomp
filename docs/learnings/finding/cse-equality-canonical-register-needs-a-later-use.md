---
title: An equality makes the first operand's register canonical unless the other lives past the cse block
kind: finding
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags: a 29-instruction setter in an N64 game
(the profile above): four stores into the object parameter, then `if (gCurrent == obj)` a call with the object's
fields, passing NULL for two arguments when a pointer field is NULL or points at 0. The target copies `obj` into
`$v1` at the entry (`move $v1, $a0`), stores and reloads through `$v1`, loads the global into `$v0` and branches with
`bne $v0, $v1`; the NULL arm and the other arm each load the two halfword fields (`lh; lh; j` / `lh; lh; jal`).

Why: cse.c records `gCurrent == obj` on the fall-through path and merges the two registers into one class
(`record_jump_cond` -> `merge_equiv_classes(op0, op1)`). `make_regs_eqv` keeps the first operand's register as the
class's canonical one unless the new one lives beyond the current cse block (`REGNO_LAST_UID > cse_basic_block_end`
or first use before its start). With `-fcse-follow-jumps` the path runs through the `if` arm and on into the `else`
arm (its label is used once and follows a barrier), so `obj`'s whole remaining life is inside the block and every
later `obj->field` is rewritten through the global's register: `obj` dies at the branch and stays in `$a0`.
Writing the comparison `obj == gCurrent` keeps `obj` canonical but makes the branch `bne $v1, $v0` (5 left, one
operand row): neither spelling of the condition is the target.

The source change, and the measured result before and after (fast_judge, then the app's compile_and_diff):
saved best 300 (one call after a one-armed `if`, which the target had duplicated per arm); the call in each arm
(`if (...) { a = NULL; b = NULL; f(a, o->x, o->y, b); } else { f(a, o->x, o->y, b); }`) 640; plus
`a = obj;` as the last statement of the function, into a local already used elsewhere: 0. The copy is dead, so
flow deletes it and it emits nothing, but `reg_scan` before both cse passes sees `obj` used after the arms, so `obj`
stays canonical and keeps its own register. The copy alone (one call) stays 300. A copy into a fresh local does not
work: jump.c deletes a set of a register with no uses before cse runs; copying into another used parameter
(`arg1 = arg0;`) works as well. `return obj;` also kept `obj` canonical but makes the function non-void.

decomp-repair family `compared_param_lifetime_tail` offers the copy for each pointer parameter that is the second
operand of an `==`/`!=`, alone and combined with the shared call written in each arm (one child), and its child
from the saved best scores 0.

Failed experiments that would otherwise be repeated: casts on either operand, `(s32)` or `void *` declarations of
the global, a local copy of the global or of the parameter, `!(a != b)`, `a - b == 0`, an early `return`, an inline
helper taking the object, a single call with locals for the loaded fields (cross-jumped back into one tail),
`goto`-built arms, arms in the other order (the operands come right but the arms swap), and a dead `(void)` read
(removed at expansion).

What is controlled evidence and what is one function: one function, verified with the app's judge; the cse rule is
read from the compiler's source (gcc-2.8.1 cse.c `make_regs_eqv`, `cse_end_of_basic_block`) and the dumps
(`passes.py --save`: the replacement first appears in `.cse` in the second arm and spreads in `.cse2`).
