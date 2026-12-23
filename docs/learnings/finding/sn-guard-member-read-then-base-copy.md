---
title: a guard reads a global as a record member and the loop takes a copy of its address (SN GCC 2.8.1 -O2)
kind: finding
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mfp64
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
An N64 save-slot search (118 instructions), SN GCC 2.8.1, -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64.
The target computes a global's address into a scratch register for a guard (`addiu $v1, $v0, %lo(G); lw $v0, 0x18($v1);
beqz; move $s0, $zero`) and copies it into a saved register inside the block (`move $s2, $v1`), where the draft loads the
saved register directly.

The source change, and the measured result before and after (scores, the judge used):
`g = (u8 *)&G; if (*(s32 *)(g + 0x18) != 0) {` became `if (((struct { u8 pad[0x18]; s32 v; } *)&G)->v != 0) {
g = (u8 *)&G;`. The app's judge: 115 -> 0. Rule: decomp-repair `guard_member_read_before_base_copy`.

Failed experiments that would otherwise be repeated:
The member read with the assignment left before the guard: 115 (no change). The assignment moved with the guard as
`*(s32 *)((u8 *)&G + 0x18)`, or `(&G)[6]`: 965 (the offset folds into the symbol). Both assignments kept: 115.
A plain typed rewrite of the loop (inline id compares, `for`) got no nearer than 465.

What is controlled evidence and what is one function:
One function; the scores above are exact-judge results on it. Why the member read keeps the base in its own register
is a hypothesis, not checked in the compiler source.
