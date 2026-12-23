---
title: A GBA object setup: staged condition constant, a dead zero and a one-bit flag set
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 60-instruction GBA object setup under
`old_agbcc -mthumb-interwork -O2`, a byte flag word set and cleared (`ldrb; orrs; strb` on `+0x28`), a few byte stores
through a child record and two callbacks stored. The saved best scored 120, four rows of order: `movs r2, #0` and
`movs r0, #1` came early.

The source change, and the measured result before and after (scores, the judge used): from the saved best, with the app's
standalone judge. (A) `if (v = 1, v &= x)` to `if ((x) & 1)`, `v` read nowhere else: alone 210. (B) a dead `s = 0;`
after `d = s;` dropped: alone 270. (C) `x = (u8)(1 | x);` written `((struct { u8 f_:1; u8 hi_:7; } *) &x)->f_ = 1;`:
alone 120. A+B+C 20, then the stored constant `0xC` through an `s32` local (`constant_store_local`) 0, accepted by the
app. decomp-repair rule `staged_condition_dead_zero_bit_set` offers A+B+C as one child.

Failed experiments that would otherwise be repeated: `prove_chain --families all` from the saved best judged all 749
children and none improved on 120; a typed clean rewrite scored 1025 and its chain stopped at 380. `do { } while (0)`
around one store (185) and chained zero stores (210-230) did not move the early `movs r2, #0`.

What is controlled evidence and what is one function: one function, each edit judged alone and combined.
