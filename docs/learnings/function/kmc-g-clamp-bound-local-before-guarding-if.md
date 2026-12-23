---
title: A float clamp's upper bound made before the guarding branch is a local (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 287-instruction N64 draw function. A block
under `if (x == 0)` clamps a float to 0..1. The target makes `1.0f` in a saved FP register before the guarding branch
(`mtc1 $at, $fs2; nop; bnez`), compares the clamp against it and copies it with `mov.s $fs0, $fs2`; a literal in the
clamp makes it in `$fv0` there instead.

The source change, and the measured result before and after (app judge-worker, confirmed with `suggest`): under `-g`
the saved best (with a 0x70 array already tried) scored 360. `max = 1.0f;` before the `if`, the clamp written with
`max`: 20. A transform array declared 0xA8 where 0x98 fits the frame: 0 (the array alone 340). decomp-repair rule
`float_clamp_bound_local_before_enclosing_if` (#4790), then `stack_local_size_adjust`.

Failed experiments that would otherwise be repeated: the function's own profile without `-g` stayed at 1343; no single
library family from the 360 form reached it (two greedy steps: 342).

What is controlled evidence and what is one function: one function.
