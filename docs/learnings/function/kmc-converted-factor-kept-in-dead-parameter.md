---
title: KMC GCC 2.7.2 -g: a converted factor kept in a parameter that is dead by then
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 64-instruction sound function of an N64 game, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g` (the profile of its
matched neighbours; the project's default has no `-g`). Its last call takes `((s32) (double expression) * 0x34) &
0xFFFC`. The target converts with `mfc1 $s0, $f2`, `$s0` being the saved register that held the fourth parameter,
read for the last time just before; ours converted into `$v0`.

The source change, and the measured result before and after (scores, the judge used):

`arg3 = (s32) (...); f(arg0, (arg3 * 0x34) & 0xFFFC);` in place of the one-expression argument. With `-g`, the saved
best went from 75 to 0 by this edit alone (isolated judge; the app recorded the clean form of it as matched).
Without `-g` the best was 535, and `-g` alone left the register rows. decomp-repair rule
`converted_factor_into_dead_parameter` (#4572) makes the edit from the saved best.

Failed experiments that would otherwise be repeated:

`prove_chain.py --families all` from the saved best under `-g` stopped at 20 (`local_weight_ladder`). Writing the
clamp as `arg1 &= ~arg1 >> 0x1F` without reusing `arg3` scored 280.

What is controlled evidence and what is one function:

One function. That a dead parameter keeps the saved register for the new value is a reading of the register rows,
not checked in the compiler source (hypothesis).
