---
title: a read of a global through a const pointer passes the prologue saves
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

An N64 course-data loader (148 instructions) under KMC GCC 2.7.2 -O2 -g. The target's `lw $s2` of a table field
sits above the `sw` of `$s5`, `$ra`, `$s1` and `$s0`; a plain `*((s32 *)((s8 *)&D + off))` keeps every save above it.

The source change, and the measured result (the app's judge): the read through `const` (`*((const s32 *)((s8 *)&D
+ off))`, or a `const Record *` cast) marks the load RTX_UNCHANGING_P, and sched.c's `true_dependence` then lets it
pass the saves: 435 -> 375 alone, 125 with the one-shot scope around the offset opened, 15 with `arg0 * 0x2C` written
`(arg0 * 11) << 2`, 0 with each arm of the shared tail call written out. Library rule: `const_read_global_offset`
(decomp-repair #4631).

Failed experiments: `volatile` read, `u32` local, declaration order and line joining changed nothing (450 -> 450);
a struct member or array read without `const` changed nothing either (MEM_IN_STRUCT does not excuse a dependence on a
save, because `$sp` counts as a varying address).

One function; the dependence rule is read from the reconstructed sched.c and rtlanal.c.
