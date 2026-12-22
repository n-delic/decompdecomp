---
title: m2c names the high half of a 33-bit unsigned division as the quotient and applies the add-and-shift again (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:
A 32-instruction N64 function testing `if (x % 7 == 0)` and filling a local `f32[3]`, `gcc-2.7.2-kmc -G0 -mips3
-mgp32 -mfp32 -O2 -g`. m2c's draft reads `temp_hi = x / 7;` then
`x != (((u32) (temp_hi + ((u32) (x - temp_hi) >> 1)) >> 2) * 7)`: `temp_hi` is only the high half of the multiply,
so the draft computes another value.

The source change, and the measured result before and after (scores, the judge used):
The whole sequence is `(u32) x / 7` (or `x % 7 == 0` for the test). With `-g`, the app's judge: 0. Without `-g`, the
best was 520: the two `nop`s after `mfhi` and the `bnel` with the zero store in its slot need `-g`. The m2c draft
under `-g` scored 1090; decomp-repair's `quotient_read_as_high_product` rule takes it to 0 in one step.

Failed experiments that would otherwise be repeated:
The same source at `-O2` without `-g` (520); chained `sp0[0] = sp0[1] = sp0[2] = v;` stores (1105 with `-g`).
`prove_chain --families all` under `-g` stopped at 550 from the draft and from the saved best.

What is controlled evidence and what is one function:
The m2c output and the rule's effect were measured on one function. `magic_high_divide` already handles the form
where m2c leaves `MULTU_HI` in place.
