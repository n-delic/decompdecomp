---
title: KMC GCC 2.7.2 -g merges an || of two different values; a guard return keeps two branches
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 169-instruction split screen view drawer of an N64 game, whose void body ends
`if (G == 1 || arg1 == 0) { calls }`. The target branches twice (`beq $v1, $v0; nop; bnez $s3`).

The source change, and the measured result before and after (scores, the judge used):

The `||` compiles to one merged test (`sltiu; xori; sltiu; or; beqz`). Written as
`if (G != 1) { if (arg1 != 0) { return; } }` followed by the body, 910 -> 0 (the app's judge).
The same function's `if (G == 2 && arg0 == 1)` had to be two nested `if`s (also merged otherwise):
with only that split the score was 910, with only the tail guard 1415.
decomp-repair rule `tail_or_guard_return` makes the guard; `andif_simple_compare_nest` makes the split.

Failed experiments that would otherwise be repeated:

`|| !arg1` in place of `|| arg1 == 0` changes nothing (910). A `switch (G)` with a `default:` that falls
into `case 1:` is also exact but reads worse. `extern volatile` on G also reaches 0, as a workaround.

What is controlled evidence and what is one function:

One function.
