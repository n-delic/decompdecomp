---
title: A fixed-point matrix packer's m2c draft needs its result flag as guard returns, its translation conversions in row order, and each row's first conversion named like its third (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 185-instruction N64 leaf (gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2`). It is the sibling of the packer in
kmc-fixed-point-matrix-pair-order-shared-conversion-local.md, with a fifth parameter. The translation comes from its own
pointer (`f32 *arg2`, minus a per-player origin at `arg0 * 0x30` unless `arg4` is set). The rotation is a 4x4 float
matrix read column-wise (`arg1[0]`, `arg1[4]`, `arg1[8]`, then `[1]`, `[5]`, `[9]`, ...). After three ±2048 range checks
the function returns 0, or packs the matrix into `s32 *arg3` and returns 1. The saved best was the raw m2c draft: 2225.

The source change, and the measured result before and after (scores, the judge used):

The sibling's matched C, with the parameters adapted, was exact at once (0; recorded by `compile_and_diff`). From the
draft, only two of its differences matter. Each was reverted alone from the match:
- The early `return 0;` for the third range check, against m2c's `var_v = 0; if ((a | b) == 0) { ..; var_v = 1; ..; }
  return var_v;`. Reverted alone: 1630. Applied alone to the draft: 2225 -> 1685.
- The translation row's order, against m2c's `Z = conv(z); X = conv(x); Y = conv(y); m[7]; m[6]; m[14]; m[15]`. The
  match writes x and y first, then `m[6]; m[14]`, then `Z = conv(z); m[7]; m[15]`. Reverted alone: 1520. Applied alone
  to the draft: 1660. Both edits on the draft: 1120.
- The flags written as `(x <= -2048.0f) | (x >= 2048.0f)` instead of m2c's pairs, and the `do { } while (0)` around the
  origin offset, are neutral (0 with either).

From 1120 the library's own steps reach 90 (`global_scalar_type` three times, then `disjoint_local_merge` twice). The
merge pairs the conversion temporaries the wrong way for the three matrix rows: the first conversion of each row takes
the name of the row's second one, not of its third. Exchanging the two names in a row's four statements gives 90 -> 60
for one row and 90 -> 0 for all three.

decomp-repair PR #4322 adds these as JSON rules:
- `result_flag_literal_guard_return` (2225 -> 1685).
- A second site on `conversion_store_after_word_pair` for m2c's three-conversions-first order with `M2C_FIELD` stores
  (-> 1660; 1120 together).
- `row_conversion_name_follows_reuse` (90 -> 0).

A greedy chain of every child (all modules, all shipped rules and these three) now goes from the raw draft to 0 by itself:
2225 -> 1660 -> 1120 -> 1020 -> 920 -> 820 -> 805 -> 90 -> 0.

Failed experiments that would otherwise be repeated:

- prove_chain with the pinned library (0.6.716) from the draft: 1050 at its 400-variant cap
  (tile_arm_chains, last_use_shift_in_place, store_pair_move).
- The current library (decomp-repair main b4deeab3, all modules and 612 rules) chained over every child from the draft:
  stalled at 1115. `conversion_store_after_word_pair` did not fire on the draft: it needs each conversion directly
  above its store and `arr[N]` stores.
- An earlier agent's port of the sibling scored 2230. Its notes suggest it read the sibling's offsets. Read them from the
  target instead: the matrix column-wise (`arg1[0]`, `[4]`, `[8]`) and the translation through the separate `arg2`.

What is controlled evidence and what is one function:

One function. The scores of each rule's children equal the hand edits' scores (the same judge). Why GCC keeps the flag
in a register, and why it numbers the webs as it does, are hypotheses: no `-dl`/`-dg` dump was read.
