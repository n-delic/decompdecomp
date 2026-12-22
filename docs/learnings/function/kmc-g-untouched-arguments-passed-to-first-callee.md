---
title: Untouched arguments passed to the first callee leave no instruction but move its address setup (KMC GCC 2.7.2 -g)
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags: a 44-instruction N64 vector helper that
builds two 8-byte records on the stack with two calls, normalises and scales one, adds them and copies the sum out
through its first parameter. KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g` (its neighbours' profile; the game's
default lacks `-g`).

The source change, and the measured result before and after (scores, the judge used): adding `-g` alone took the
saved best from 320 to 60, leaving two rows: `addiu $a0, $sp, 0x10` sat before `sdc1 $f20` in the target and after
the `nop` in ours. The first callee takes the caller's own three arguments as well as the out record
(`f(&out);` became `f(&out, a1, a2, a3);`): the registers still hold them, so no instruction is added, only the
schedule moves. 60 -> 0 with the app's judge. The library's `param_in_argument_slot` finds this in one child from
the saved best when it is judged under `-g`.

Failed experiments that would otherwise be repeated: none; the change under the function's own profile (without
`-g`) was not measured.

What is controlled evidence and what is one function: one function.
