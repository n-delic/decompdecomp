---
title: a search loop with disjoint masks stays as an empty loop with move v0,zero; bnez (KMC GCC 2.7.2 -O2 -g)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: controlled
date: 2026-12-23
---

A 90-instruction N64 table search: four `for (i = 0; i < p->count; i++)` loops in an if/else chain over an argument,
each returning `p->values[i]` for the first entry whose flag byte passes a mask. In the target the third loop reads
no byte, but has `move $v0,$zero; bnez $v0` in its body, still increments a byte pointer, and keeps `$v1` occupied.

That loop's condition is masked with two disjoint constants, so it is always false:
`if (p->flags[i] & mask & 0xF8)` after `mask = arg1 & 7;`. The branch is folded too late to delete, and the
registers allocated for it stay taken. m2c drops the whole body and leaves `do { i++; } while (i < count);`.

Scores (the app's judge): goto/do-while draft 2895, plain `for` loops with early returns and no third condition
missing the loop body; with `flags & 7 & (arg1 & 0xF8)` 265; `mask = arg1 & 7;` in the third and fourth branch with
`flags & mask & 0xF8` in the third and `flags & 7 & mask` in the fourth: 0.

Would otherwise be repeated: the mask inline only (`& (arg1 & 7)`), or assigned only in the fourth branch, stops at
145; assigned before the if chain or in the branch condition gives no more than that without the third loop's
assignment.

One function; the spellings were compared by grid over the two loops.
