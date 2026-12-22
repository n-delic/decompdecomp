---
title: A fixed-point matrix packer writes each row's word pair before the next conversion, with one local for every conversion (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 184-instruction N64 leaf (gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`). It converts a float 3x3 rotation and a
translation, offset by a per-player origin and range-checked against ±2048, into an `Mtx`. Each pair of elements goes
through `trunc.w.s` into `e1`/`e2` and is stored as `(e1 & 0xFFFF0000) | ((u32) e2 >> 16)` and
`(e1 << 16) | (e2 & 0xFFFF)`, the guMtxF2L shape. The translation row is `(x, y)`, then `(z, 1)`:
`m[7] = (Z & 0xFFFF0000) | 1; m[15] = Z << 16;`. In the target, the stores of the translation row come out as
`sw 0x1c; sw 0x18; sw 0x38; sw 0x3c` (the second scheduler moves `m[7]` first). One register (`$a3`) holds x, then z,
then every first element of the rotation, and `$t0` holds every second.

The source change, and the measured result before and after (scores, the judge used):

Scores are from the app's judge (`fast_judge.py`, confirmed with `compile_and_diff`, which recorded the match).
- The saved best (a Haiku draft: X, Y, Z, A, B locals, `m[7]` written first as the target's stores suggest): 1595.
- The app's library chain: `combined_integer_lifetimes` (A and B folded into Z and Y) 1450, then `last_shift_reuse`
  (`m[14] = ((X <<= 16)) | ...`) 315.
- The row's pair written before the next conversion, `m[6] = ..; m[14] = ..; Z = (s32) (z * 1048576.0f); m[7] = ..;
  m[15] = ..;` (a grid over those five lines, 240 orders): 315 -> 15. Only the `$a3`/`$a0` rows of x were left.
- x converted into the same local as z (`Z = (s32) (x * 1048576.0f); ...; m[14] = (Z << 16) | (Y & 0xFFFF);`), with
  the in-place `<<=` written as a plain shift: 15 -> 0.

So: write the stores in source order (row by row, integer word then fraction word), not in the target's store order.
Use one pair of locals for every conversion, as guMtxF2L does. decomp-repair rules `conversion_store_after_word_pair`
(315 -> 15) and `final_shift_reuse_plain` (with `merge_integer_lifetimes`, 15 -> 0), PR #4271.

Failed experiments that would otherwise be repeated:

- Moving only `m[6]` above the conversion: 465. Moving the whole conversion below `m[15]`: 285.
- At the final order, the plain shift on X (no merge): 775. The merge keeping `(Z <<= 16)`: 630.
- prove_chain from 315 (1615 children, every one judged) and from 15 (1614 children, `--combine 10`) found nothing.
  Current decomp-repair main, all modules and all 548 rules, found nothing from either.

What is controlled evidence and what is one function:

One function. The scheduler explanation for the store order is a hypothesis: no `-dS`/`-dR` dump was read.
