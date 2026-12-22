---
title: A float global updated in both arms is read before the if and summed into a local; a default set in both arms goes before its override (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
families: base_pointer_arm_compound_sum, arm_duplicate_default_sink, arm_private_rename
---

What the function (or case) looked like and the exact compiler and flags:

A 51-instruction N64 frame-time update, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. It adds an unsigned tick count
converted to float and divided by 60.0f (NTSC) or 50.0f (PAL) to a float global, copies a word between two globals,
then stores 0.04f or 0.033333335f as the frame time. The target loads the float global (`lwc1 $ft1`) in the delay slot
of the first `beqz`, before either arm, converts the u32 in each arm (two `cvt.d.w; bgez; add.d 2^32` expansions, one
pool double each), loads 60.0f or 50.0f in each arm, and shares one `div.s; add.s` after the join (cross-jumped), with
the sum in `$fv0`, not in the loaded value's register. The m2c draft had a `f32 *__base = &G;` pointer updated as
`(*__base) += x / 60.0f;` in each arm, the `0.04f` default assigned in both arms, and the conversion spelled out.

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, confirmed with `setup.py try`), from the saved best of 615:
- E2: `g = G;` before the `if`, `s = g + x / 60.0f;` / `s = g + x / 50.0f;` in the arms, `G = s;` after the join:
  260 alone. `g += ...` in the arms and `G = g;` (one local for both) is 25 at best: the `add.s` result must be a
  fresh pseudo to land in `$fv0`. `G = g + x;` after the join with only the quotient in the arms is 620 (the `add.s`
  is scheduled after the next block's loads).
- E3: the `t = 0.04f;` duplicated in both arms written once just before `if (osTvType != 0) { t = 0.033333335f; }`:
  1050 alone (worse), 65 with E2.
- With E2 and E3, `arm_private_rename` (one arm's conversion local renamed) gives 0; so does writing the conversion
  inline as `(f32) *(u32 *) p` (the fold `unsigned_double_bias_fold` alone keeps 65).

decomp-repair rules `base_pointer_arm_compound_sum` (E2) and `arm_duplicate_default_sink` (E3), PR #4198:
`prove_chain.py` with those two and `arm_private_rename` goes 615 -> 260 -> 60 -> 0 from the saved best; before them,
`--families all` found no step from 615.

Failed experiments that would otherwise be repeated:

- A ternary divisor or a ternary sum (`G += c ? x / 60.0f : x / 50.0f;`): 420.
- Divisor and quotient in locals set in the arms (`x = (f32) u; d = 60.0f;`) with one `G += x / d;`: 1785.
- The arm stores written as `G = g + ...` in each arm: 705.

What is controlled evidence and what is one function:

One function. The register reason (a fresh sum pseudo takes `$fv0` where `g +=` keeps the loaded value's register) is
read from the diff, not from the allocator dumps: a hypothesis.
