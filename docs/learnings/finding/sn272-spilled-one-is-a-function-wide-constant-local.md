---
title: A constant loaded again at each use of an outer loop is a function-wide local that got no register
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

A 204-instruction N64 main loop (`while (1)` around a `while` and two four-element float copy loops). The saved best was
tuned under another compiler profile (1565, 1475 under build 0006). A plain rewrite of the target judged under
`sn-n64-272-0006 -G0 -mips3 -O2` scored 930, and three edits took it to 0:

1. **930 -> 885: order of first use decides the hoisted bases.** The target sets up `lui $s4, %hi(B)` before
   `lui $s3, %hi(A)` in the inner loop's preheader. loop.c moves invariant addresses out in the order the source first
   names them, so `B[1] = B[0];` belongs above `A[3] = 0; ... A[0] = 0;`. The scheduler puts the `lbu` at the top either
   way, so the loop body does not show it. decomp-repair rule `array_copy_above_zero_run` (undoing only this edit in the
   match: 50, and the rule gives 0).
2. **885 -> 110: the constant 1.** The target has `addiu $a2, $zero, 1` or `addiu $a3, $zero, 1` at every use in the outer
   loop, but a saved register for the `1` the inner loop compares with. With literals, loop.c hoists every `1` and
   merges them into one pseudo (12 refs, priority 0.170), which takes `$s7`. A local set at the top (`s32 one = 1;`)
   used at the outer loop's four stores and compares lives over the whole function, is allocated last and gets no
   register, so reload loads the constant again at each use. The inner `result != 1` stays a literal (the local there
   too: 1195). The sites only pay off together: two on one global 115, a third 220 or 425, all four 0.
3. **110 -> 0: a counter per loop.** One `i` for all three loops, or one shared by the two copy loops, gives the
   counter `$v1`; a counter of its own for each gives the target's `$a1` (`arm_private_rename` offers this).

Rule: a small constant loaded into `$a2`/`$a3` again and again in a function that uses all nine saved registers is a
spilled pseudo, not a literal: give it one local for the whole function. `loop_store_literal_local` offers the local for
one global at a time; the child with every site is on the repair list.
