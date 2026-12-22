---
title: a call argument K + i * S narrowed at each call in a counted loop is a local stepped in the for header, passed (s16)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 445-instruction N64 menu handler that draws a column of text lines. It has two
`for (i = 0; i < 2; i++)` loops, each calling `f(g(T[page].m[i], 0xA5), K + i * 10, T[page].m[i])` with K 0x84 and
0xC0. Then come button handlers, one of them a 4-case switch on a global. In the target, each loop steps a saved register
by 10 (`addiu $s2, $s2, 0xA` in the call's delay slot) and narrows it into the argument at every call
(`sll $a1, $s2, 16 ... sra $a1, $a1, 16`). The callee's matched C takes `(s16 value, s16 param, s32 index)`.

The source change, and the measured result (the app's judge through `fast_judge.py`, then `compile_and_diff`):
- m2c's compare tree on the global (`if (v != 1) { if (v < 2) { if (v != 0) goto past; ... } if (v != 2) { if (v != 3)
  goto past; ...; var = 4; goto join; } ... } ...; var = 3; join: G = var; F = 1; return;`) written as
  `switch (v) { case 0: ...; return; case 1: ...; G = 3; F = 1; return; ... }`, the join's tail copied into every case
  (jump2 cross-jumps them back into the target's `j join; addiu $v0, K`): 2225 -> 1060.
- The loop argument as a local stepped in the header and narrowed at the call,
  `for (i = 0, y = 0x84; i < 2; i++, y += 10) { f(.., (s16) y, ..); }`: 1060 -> 0. The prototype
  `void f(s16, s16, s32);` with plain `y` gives the same 0. So does the cast with no prototype.

Failed experiments that would otherwise be repeated:
- The stepped local alone, with no narrowing (unprototyped callee): 900. The argument is passed whole.
- The narrowing alone on `K + i * 10` (a `(s16)` cast, or the s16 prototype): 2640. loop.c reduces `i * 10` to a giv,
  and combine folds the shift into it, so the loop steps `i * 0xA0000` with `lui $v0, 0xA; addu` and there's no per-call
  `sll`/`sra`. The narrowing only stays at the call when the stepped value is the user's own biv. (A hypothesis from
  the output, not read in loop.c.)
- `y = K;` before the loop and `y += 10;` as the body's last statement, instead of the header: 240 with the
  prototype, 1140 without.
- The saved best (2125) the searches had reached carried a fenced copy of the code after the `if` inside the `v != 0`
  arm. Its plain form scored 2175. A clean rewrite from the target's assembly was the faster way out.

What is controlled evidence and what is one function: one function, two loops. Both rewrites are judged exact in the
app. decomp-repair rule `loop_argument_stepped_narrow_local` (RetroReversing/decomp-repair#4308) proposes the loop step
as one child from the 1060 source, and that child judges 0. The switch step is on the repair list (1797935075-e78d):
no current family or rule turns this ladder (balanced tree, pivot 1, value-join label, `goto` default past the `if`) into
the switch.
