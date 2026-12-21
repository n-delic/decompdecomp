---
title: IDO -O1: a frame slot stored after the compare's branch is set inside the taken arm
kind: finding
compiler: ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags: a sound-log reader in an N64 game built
by IDO 5.3 (`-g3 -O1 -mips1 -G 0`) compares a read index with a write index and, when they differ, keeps the read
index in a frame slot and steps it. The target loads the write index first, then the read index, branches, and
stores the slot (`sw $t9, 0x1c($sp)`) in the taken arm after the branch's delay slot; m2c writes
`sp1C = D_read; if (sp1C != D_write) {`, which stores the slot before the branch (score 180).

The source change, and the measured result before and after: the slot assigned as the arm's first statement,
`if (D_read != D_write) { sp1C = D_read; ...}`: 180 -> 0 (fast judge, linked). The value stays in the register
the compare loaded, so IDO -O1 needs no second load. The operand order decides the load order: `D_write != D_read`
scores 80 (loads swapped).

Failed experiments that would otherwise be repeated: the assignment inside the test, `(sp1C = D_read) != D_write`
in either order, scores 160 (the store moves into the delay slot before the branch); keeping `sp1C = D_read;` and
only swapping the compare scores 185.

What is controlled evidence and what is one function: one function; the same shape (a slot set just before an if
that tests it, stored after the branch in the target) is worth trying where a slot store sits after `beq`/`bne`.
