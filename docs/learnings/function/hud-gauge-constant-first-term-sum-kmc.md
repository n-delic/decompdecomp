---
title: A HUD gauge function: constant-first sums and an in-place squared factor
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

A 292-instruction HUD gauge function (KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`): two clamped, sine-jittered
needle angles, each limited against its previous value.

Source changes from a typed rewrite, with `-g` (app judge, 4740 recorded to 0):

- `-g` alone: 3975 to 2795 (the saved profile lacked it).
- `angle = K - (s32) x;` written `angle = K; angle -= (s32) x;` with the constant above the clamp: the target loads
  it in the clamp's `bc1t` delay slot. `angle = (s32) x + K;` likewise written constant first (`addu a1, a1, v0`).
- `speed * (speed * K) * M` written `speed *= speed * K;` then `(speed * M)`: `mul.s $f4, $f4, $f0` (15 to 0).
- A clamp as `if / else if`, not a nested ternary (the ternary adds a `mov.s`): 830 to 645.
- A scalar table pointer read as `extern s32 D[]; D[0]` removed the last load-order difference.

The constant-first sum and the squared factor are now the decomp-repair rules `assigned_sum_constant_first_steps` and
`float_self_product_factor_in_place`. One function; not a universal rule.
