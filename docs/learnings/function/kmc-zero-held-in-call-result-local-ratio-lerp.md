---
title: A float 0.0f held in the next call result's local, the ratio in its own local, and a fenced blend (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

An N64 frame-time clamp, 123 instructions, under `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g` (the `-g` added for this function; the
saved best scored 315 without it and 185 with it). Every opcode matched; only float registers differed.

Measured with the app's judge from the `-g` seed, after the two-statement blend was joined into one sum (185 -> 20, or 15 with the ratio term first):

- The float local of the next call's result already holds the zero: `x == (v = 0.0f)`, `s < v`, `s = v`. The target has `0.0f` in that
  local's register, so the value the reused temporary first held moves to another one.
- The ratio `t = n / (d - t);` gets a local of its own.
- The blend `(ratio * hi) + ((1.0f - ratio) * lo)` sits in `do { } while (0)` (scaffolding: a fence round the ratio's assignment also gives 0).

Any one or two of the three leave the score where it was or worse (15 -> 15, 35, 65); all three give 0. decomp-repair rule
`float_zero_in_call_local_ratio_lerp` does them in one child.

Failed experiments: separate `var_ft0_2` for the tail quotient, reading the lower bound twice instead of keeping it in a local, the ratio
assigned after the call. This is one function.
