---
title: A constant flag m2c folds to if (1 != 0) is a local set inside the loop (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc
evidence: observation
date: 2026-12-23
---

An N64 racing game's overlay draw of 347 instructions, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The target holds 1 in a saved
register (`addiu $s6, $zero, 1`) and tests it three times in a loop (`beqz $s6`); m2c writes `if (1 != 0)`.

A local assigned 1 first in the loop body, with `if (flag)` at each test, took the candidate from 2975 to 0
(app judge). Assigned before the loop beside `i = 0` it was emitted in the other order (1166 against 1080).
decomp-repair `constant_true_test_flag_local` writes the edit.

In the same function `i + 4` shared by a record address and a byte array subscript needed one index local
(2382 to 0, `subscript_sum_shared_index_local`).

Controlled evidence: none beyond this one function.
