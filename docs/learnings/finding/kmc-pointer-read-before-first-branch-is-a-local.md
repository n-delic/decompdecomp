---
title: KMC: a pointer field loaded before the first && branch was held in a local
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 17-instruction flag latch of an N64 racing
game, `if (G == 0 && (*p->word & 1))`, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` with `-g` added. The target is
`lw $v0, G; lw $v1, 0x10($a0); bnez $v0; nop; lw $v0, ($v1)`: the second conjunct's pointer is loaded before the first
conjunct's branch.

The source change, and the measured result before and after (scores, the judge used): `s32 *word = p->word;` before
the `if`, the condition reading `*word`. App judge: the draft 215 with and without `-g`; the local alone 300 (the load
fills the branch's delay slot); the local with `-g` 0.

Failed experiments that would otherwise be repeated: `-g` alone changes no score.

What is controlled evidence and what is one function: one function. decomp-repair rule
`condition_field_pointer_local_before_if` (#4487) writes the local.
