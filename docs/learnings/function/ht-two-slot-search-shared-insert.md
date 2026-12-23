---
title: two searches over a pointer table, each inserting and returning
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 57-instruction slot claimer: a first loop over a 3-entry pointer table looking for a free slot, then, on a flag, a
second loop looking for a slot to evict. Both end in the same insert code (`jal`, `jal`, `sw` through the slot cursor in
`$s2`, `j` to the epilogue), which sits inside the second loop with the first loop branching into it.

Two plain `for (i = 0; i < 3; i++)` loops over `D[i]`, each with the insert statements and `return 1;` written inside its
`if`: exact (0, the app's judge). The compiler cross-jumps the two copies and reduces each loop's address to the same
saved register.

Measured (all `-g`): the m2c goto draft 1210, then 1070 (`void_ptr_ptr_step_quarter`), no further step in 861 library
children. Typed loops with a shared `goto play;` after them 1841, then `goto_shared_tail` gives 0. A hand-written
`T **slot` cursor with `play:` inside the second loop 300 (`$s1`/`$s2` exchanged: one user cursor outranks the
parameter). The same source without `-g` scores 160.
