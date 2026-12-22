---
title: A three-field OR-packed call argument with its first two fields staged in a local (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An 82-instruction N64 record initialiser (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile)
that zeroes three colour bytes of a record and passes them twice to setters as a 5551 colour with alpha 1:
`((r << 8) & ~0x7FF) | ((g * 8) & 0x7C0) | ((b >> 2) & 0x3E) | 1`. The target computes `r|g` first, then `b`, and ties
the result to `b`: `or $v1, $v1, $v0; srl $a0, $a0, 2; andi $a0, $a0, 0x3e; or $a0, $a0, $v1; ori $a0, $a0, 1`, the
same in both calls. m2c grouped the two calls differently: `f((R | G) | (B | 1))` (combine drops `b`'s `andi`, since
`(b >> 2) & 0x3E | 1` equals `(b >> 2) | 1` for a byte) and `f(B | (R | G) | 1)` (registers right, but `b` is loaded
and computed first).

The source change, and the measured result before and after (scores, the judge used):

Both calls written with the first two fields in a local of their own before the call:

```c
rg = ((p->r << 8) & ~0x7FF) | ((p->g * 8) & 0x7C0);
setPackedHalfword(((p->b >> 2) & 0x3E) | rg | 1);
rg2 = ((p->r << 8) & ~0x7FF) | ((p->g * 8) & 0x7C0);
setPackedHalfwordAlt(((p->b >> 2) & 0x3E) | rg2 | 1);
```

The app's judge (`fast_judge.py` and `compile_and_diff`): saved best 315 -> 0. The first call alone 150, the second
alone 165, both 0. A block-local per call (`{ s32 pair; pair = R | G; f(B | pair | 1); }`) is also 0; one `rg` shared
by both calls is 280 (it is set twice, and the second call's `$v0`/`$v1` swap). Hypothesis, from the dumps
(`passes.py`): local-alloc ties an `ior`'s output to its first operand that dies, so `b`'s term must be the first
operand of the final `or` while `r|g` is already computed; in one expression `expand_expr` expands the first operand
first. decomp-repair rule `or_pack_pair_stage` (RetroReversing/decomp-repair#4134) emits the combined child from the
saved best (0) and from the flat `R | G | B | 1` form (495 -> 0).

Failed experiments that would otherwise be repeated:

- All eight groupings of the four terms in each call (64-candidate grid): best 200 (`R | G | (B | 1)` then
  `R | G | B | 1`); none reaches the tie without the local.
- The three bytes read into `u8` locals first, then `B | (R | G) | 1`: 480, the same as without locals.
- `prove_chain.py --families all` on the 200 seed: no child of 400 judged improves (the library's `reassociate`
  offers every grouping but no staging).

What is controlled evidence and what is one function:

One function, two calls in it; each staging measured alone and together. The local-alloc tie is a hypothesis read from
the dumps, not checked against `local-alloc.c` line by line.
