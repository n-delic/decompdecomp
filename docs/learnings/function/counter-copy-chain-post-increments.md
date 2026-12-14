---
title: counter copy chain post increments
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

An N64 game's 86-instruction setup routine (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`) fills three 64-byte
table slots with `f((i << 6) + base, ...)` and passes the final count to a later call. The target keeps `i` in
`$s2` and steps it with `addiu $s2,$s2,1` right after each argument's `sll`. m2c spelled the steps as copies into
temporaries (`temp = i + 1; t = temp; f(i); i = t + 1; f(t); f(i); g(..., i + 1);`), so the compiler stepped by two
into a second register (`addiu $a0,$s2,1; addiu $s2,$s2,2`) and computed `i + 1` for the last call in `$v0`.

The source change, and the measured result before and after (scores, the judge used):

`f((i++ << 6) + base, ...)` three times, the copies dropped, `g(..., i)` with its `do { } while (0)` fence opened:
610 -> 0 (fast_judge, then the app's compile_and_diff: matched). The diff's summary line ("the target has
`addiu $s2, $s2, 1`; yours has `addiu $s2, $s2, 2`") pointed straight at it. decomp-repair family
`counter_copy_chain_postinc` emits this child from the saved best.

Failed experiments that would otherwise be repeated:

The 140 children of the 315 library families run on the saved best stayed at 610:
`increment_into_call_argument` and `postinc_copy_merge` each fold one step, not a chain of copies.

What is controlled evidence and what is one function:

One function. The rule (a chain of `X = Y + 1` copies feeding consecutive call arguments is the source's `i++`) is
general to GCC: the copies give each value its own pseudo, so combine sees `i + 2` and never a single stepped register.
