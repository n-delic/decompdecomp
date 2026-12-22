---
title: a heading matrix placed on the ground under an object (80 instructions, KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function looked like: a surface-height lookup and a 3x4 `f32` array on the stack (position, then a rotation
about the up axis: `cos, 0, sin / 0, 1, 0 / -sin, 0, cos`) passed to an init call. The product subtracted from the
sampled height was a local computed before the call (`mul.s` in the `jal`'s delay slot).

Change and result (the app's judge): the saved best was 941 under `-O2` and 521 under `-O2 -g` (the matched
neighbours' profile). Writing the matrix in element order (`matrix_store_order`) gave 150; the first diagonal entry
then read the sine's member (`lwc1 $f0, 0xc` for the target's `lwc1 $f0, 8`), and reading the other diagonal's member
gave 0 (decomp-repair rule `yaw_matrix_diagonal_member`). A typed rewrite was exact at the second compile.

Failed: the offset fix without the store order is no better (531). Under `-O2` without `-g` neither gets close.

One function; the rule's claim (both diagonals are the cosine) is geometry, not a compiler behaviour.
