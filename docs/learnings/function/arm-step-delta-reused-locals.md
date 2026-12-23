---
title: arm step delta reused locals
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 66-instruction GBA animation step (old_agbcc `-mthumb-interwork -O2`): it takes the last step's deltas off the
position, reads the next deltas from two tables indexed by a step counter, adds them, wraps the counter with
`ands r1, r4; cmp r1, r4` and counts a loop down. The entry has `adds r5, r0, #0x0; mov r12, r5` and the final
function-pointer store goes through `mov r1, r12; str r0, [r1, #0x3C]`.

The source change, and the measured result before and after (scores, the judge used):

From m2c's draft (app judge 700), each edit alone is worse or no better:

- the step counter's `u8` temporary as `s32` (1195);
- the old deltas read into the same two locals that later hold the new ones, before the subtractions (470);
- the last store through a second copy of the first parameter, `Obj *self = obj;` (1190).

All three together give 60 (one order row), and the two tables declared/subscripted as `s32` (`((s32 *)D)[i]`)
give 0. decomp-repair #4942 `arm_step_delta_reused_locals` emits the three as one child; `linear_subscript_view`
does the fourth. A typed rewrite (`extern s32 D[]`, records, an inline `SetAnim`, `Obj *self = obj;`) was exact at
the second compile.

Failed experiments that would otherwise be repeated:

`prove_chain.py --families all` from the draft judged 1620 children and none improved on 700.

What is controlled evidence and what is one function:

One function.
