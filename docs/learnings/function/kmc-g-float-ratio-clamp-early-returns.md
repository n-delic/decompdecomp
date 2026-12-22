---
title: A float ratio clamped to 0..1 needs its own early returns, not an inverted guard (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

An N64 racing game's 108-instruction leaf-calling function returning the fraction of a point across a track segment
(`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`): `t = n / d` when `d != 0.0f`, clamped to 0..1, else 0.

The source change (app judge-worker, confirmed by the app's `suggest` recheck):

- Profile: add `-g` (target has `nop` after `mtc1` and before `mul.s`). The saved best goes from 1145 to 775.
- `if (!(t < 0.0f)) { if (t > 1.0f) return 1.0f; return t; }` falling to the outer `return 0.0f;` ->
  `if (t < 0.0f) return 0.0f; if (t > 1.0f) return 1.0f; return t;` (775 -> 0). The inverted form ends in a plain `bc1t`
  where the target has `bc1tl; mov.s $f0, $f4`. An `if / else if / else` with a return in each arm is also exact.

`prove_chain.py --families all` under `-g` reaches 0 from the saved best by itself in one step
(`debug_constant_initialization`), so the profile was what the search lacked.

One function; not a controlled experiment.
