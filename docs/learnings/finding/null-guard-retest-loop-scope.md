---
title: A pointer retested after its early-return guard needs a loop scope and no cse2
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64 -fno-rerun-cse-after-loop
evidence: observation
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

A 196-instruction N64 actor update (SN GCC 2.8.1). After `t = findHit(...)` the target has `bnez $s1, HIT` (with
`addiu $v0, 1` stolen into its slot), the `gActorTarget->type != 0xFFFF` early return, and then a redundant
`beqz $s1, SPAWN` (always taken) with the same `addiu` in its slot, before the hit block `if (t != NULL) {..}`.

The source change, and the measured result before and after (scores, the judge used):

`if (t == NULL && type != 0xFFFF) return;` or the nested `if` scored 600: cse (cse2 with the plain form) proves
`t == NULL` on the fall-through and turns the retest into `j`. `do { if (t != NULL) break; if (type != 0xFFFF) return; }
while (0);` scored 400 under the function's old profile: cse1 stops at the loop notes, but cse2 (`.cse2` dump) still
folds it. The same source with `-fno-rerun-cse-after-loop` was exact (app trial, applied with `suggest`). The saved
best's search scaffold (`while (t == NULL) { if (..) return; do { break; } while (0); }`) was 320 and 410 under the new
profile. decomp-repair `null_guard_loop_scope` writes the scope from either form (best -> 0 in one child).

Failed experiments that would otherwise be repeated:

`-fno-thread-jumps` with any guard form: 110 (the first `bnez` then lands on the retest, not the hit block).
`-fno-cse-follow-jumps`, `-fno-cse-skip-blocks`, `-fno-expensive-optimizations` on the `&&` form: 600.

What is controlled evidence and what is one function:

One function. The pass attribution (cse2 folds the retest in the loop form) is read from the `-da` dumps.
