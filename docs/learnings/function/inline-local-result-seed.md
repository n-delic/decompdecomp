---
title: inline local result seed
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
families: inline_local_result_seed, local_weight_ladder
---

What the function (or case) looked like and the exact compiler and flags:

A 121-instruction N64 table-lookup function (SN GCC 2.7.2, `-G0 -mips3 -O1`) with a `switch` whose two arms share a tail
`val = lookup(x, len, 16, p);`, the inline helper loading a signed byte into a local and returning
`(s8)b * (s8)T[x - (n - k)]`. Saved best 45: nine register rows, `len` in `$a1` where the target has `$v1`, and the
loaded byte in `$v1` where the target puts it in `$a1` (the result's register, `mult $v0,$a1; mflo $a1`).

The source change, and the measured result before and after (scores, the judge used):

1. Seed the result with the helper's operand: `val = (s8)*(volatile u8 *)(p+1); val = lookup_seed(x, len, 16, val);`
   with the helper taking the byte as a parameter and the product written `(s8)T[...] * b`: 45 -> 70 (`len` now in
   `$v1`, but `x` and `val` swapped `$a1`/`$a2`: `val` gained refs but a longer life, priority 0.536 below `x`'s 0.667).
   `b * (s8)T[...]` gives the same 70 but ends at 5 after step 2.
2. The result variable's weight ladder (`local_weight_ladder`): extra `do { } while (0)` around the `linear` arm's
   assignment, the triangular arm and the final product: 70 -> 0. Each of the three alone, or any two, stays 70.

Judged with the app's judge-worker (`fast_judge.py`) and confirmed by `compile_and_diff` (matched).
decomp-repair `inline_local_result_seed` offers the combination as one child (child 74 of 122 from the saved best).

Failed experiments that would otherwise be repeated:

Swapping the product inside the original helper 305; non-volatile byte 430; staging the index or coefficient 435-640;
`len`/`x` type changes (u16 1000+, s16 95, u32 460); inlining the index outside a helper 220 (the index reassociates to
`(x + 16) - len`); a separate block-local for the byte 45; wrapping only the seeded call 70.

What is controlled evidence and what is one function:

One function. The do-while(0) scaffolding the match relies on is the weight ladder's; polishing may remove it only if the
allocation holds.
