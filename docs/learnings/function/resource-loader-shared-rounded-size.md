---
title: resource loader shared rounded size
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

A 101-instruction N64 resource loader (reads a 20-byte directory record from ROM, allocates a node sized by
`(size + 1) & ~1` plus a header, then either reads the data directly or reads a compressed copy into a temporary chunk
and inflates it). KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`; the saved profile lacked `-g` (the signs were the
unfilled `jr $ra` delay slot and its eight matched neighbours all using `-g`).

The source change, and the measured result before and after (scores, the judge used):

From the m2c draft (score 737 saved, 577 under `-g`): typed the record as a struct (size words plus a four-byte tail
copied byte by byte into the node), wrote the node as a struct, swapped the compare to `size != csize`, ordered the
node stores so `a` precedes the zero store, and held the rounding in ONE local (`n = (size + 1) & ~1;` before the
first allocation, again before the second, again in the else branch). Scores 616 -> 275 (shared `n`) -> 160
(else branch sets `n`) -> 0 once `-g` was added to the profile (exact `compiler_experiments` trial, applied per function).
App judge, `fast_judge.py` for every step.

The shared local is what moved the registers: with the roundings inline, the node pointer took `$s1` and the
temporary `$s2`; with one local `n` live across the first allocation (more refs, a longer life than two inline
temporaries) it takes `$s1` and the node pointer `$s2`, as in the target. GCC 2.7.2 orders saved-register
choices by priority (refs * log2(refs) / live insns), so a variable written twice outranks two single-use temporaries.

Failed experiments that would otherwise be repeated:

Reordering the declarations of `n`, `node` and `tmp` (275 -> 275 for all six orders): declaration order does not
decide priority. Setting `n` only at the first and second use (275) still left the else branch as an inline expression;
the extra set in the else branch is what reached 160.

What is controlled evidence and what is one function:

One function. The permuter family `rounded_size_shared_local` (decomp-repair) proposes the shared local from an
m2c draft that rounds inline at two or more statements.
