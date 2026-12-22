---
title: A value return type with no return statement keeps a KMC -g epilogue off; void is exact
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 205-instruction N64 sound-state update (`if (mode == 1) { ... } else { ... }`, calls in both arms, no return
value), KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The saved best, under the project's flags without `-g`,
had every instruction right except order around the epilogue, and was declared `volatile short` with no `return`
statement anywhere.

The source change, and the measured result before and after (scores, the judge used):

`volatile short f(void *)` to `void f(void *)`, compiled with `-g`. App judge and fast_judge: saved best 120;
`-g` alone 100 (rows: `jr $ra` and `addiu $sp` order, a `nop` and the `j` targets before the last counter
decrement); `void` alone 160; both 0.

Failed experiments that would otherwise be repeated:

Under `-g`, `volatile s32`, `s32` and `short` all stay at 100: only `void` moves it. No decomp-repair family makes
this function `void` (`narrow_return_unextended_void` needs `$v0` untouched after the last call, and rewrites
`return v;`, of which there is none).

What is controlled evidence and what is one function:

The four scores are controlled; it is one function. A matched near-duplicate in the same game is `void` under
`-g` too.
