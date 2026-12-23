---
title: A shared float zero local and a scaled call argument as its own compound statement (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 232-instruction N64 steering function, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`.

- `mov.s $f26, $f22; nop; mul.s` after a call: the source set a float local to `0.0f` there and used it for the later
  `x * zero`, `v >= zero` and `t + zero`. Literals there: 335; the local: 0.
- One missing `nop` between `lwc1` and `mul.s` in `f(g(v * k, lo, hi), ..)`: write `v *= k;` as its own statement and
  pass `v` (100 -> 0).
- One float local for successive roles (limit, sine, result) gave the target's registers (400 -> 100).

Failed: operand order, the product on the `+=` line, and clamping into the local first all stayed at 100-110.
Rules `call_argument_scale_compound_before` and `float_zero_factor_local_shared` (decomp-repair #5158). One function.
