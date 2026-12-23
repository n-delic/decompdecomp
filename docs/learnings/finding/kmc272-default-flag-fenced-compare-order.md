---
title: A constant default compared before it is loaded: a flag plus a one-shot default (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 370-instruction HUD drawer of an N64 racing game. The target has `lw $s1; sltiu $v0, $s1, 0xa; lui $at; ...; mtc1 $at,
$f0; nop; beqz $v0` for `w = 405.0f; if (n < 10) w = 414.0f;`, where that C loads the constant first and compares next
to the branch (the app's judge: 60, two reordered rows).

Exact (0): `flag = n < 10; do { w = 405.0f; } while (0); if (flag) { w = 414.0f; }`. This is scaffolding, not
necessarily the source. decomp-repair rule `default_flag_fenced_set` does it.

Failed: the flag without the loop, the loop without the flag, `?:`, if/else, `static inline` helpers for the flag or
the pick, assigning the default before the load (all 60); `do { flag = n < 10; } while (0);` (80).

Same function, on the way (all with `-g`): the second block computes `y + 25.0f` minus a global into the first block's
dead y-offset local (a new local: 110 against 60), and its callee is variadic, `(f32 x, f32 y, s32 fmt, ...)`, so the
floats go in `$a0`/`$a1`.
