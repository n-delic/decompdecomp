---
title: a range test compiled again after the preceding if's store is a plain second if, not a flag local (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 208-instruction N64 results-screen setup,
`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`. The target computes `sltiu $v0, $a1, 9` in a branch's delay slot and
again after that branch's arm stores a counter, then branches once.

The source change, and the measured result (the app's judge): drafts held the test in a flag set before the `if` and
again inside it (110 with everything else exact). Two plain statements, `if (c != ' ') { n += 1; } if (size >= 9U) {
n += 1; }`, are exact (0): the compiler's delay-slot duplication writes the second compare. The library's
`delay_slot_duplicate` family finds this step by itself.

The same function's other rows came from floating constants passed after two integer arguments: a call in each arm
with all six arguments (the last two stored at 0x10 and 0x14 of the stack), declared `f32`.

Failed experiments that would otherwise be repeated: declaring the second callee's last two arguments as `s32` bit
patterns, as its saved definition does, scored 615; the caller needs an `f32` prototype.

What is controlled evidence and what is one function: one function.
