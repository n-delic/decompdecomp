---
title: a float predicate with the last test the wrong way round and its parameter reused (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-23
---

An N64 game's 83-instruction segment-against-sphere test (three subtractions into two `f32[3]`, two dot products,
two early `return 0` and a final 0/1), gcc-2.7.2-kmc `-G0 -mips3 -mgp32 -mfp32 -O2 -g` (the neighbours' profile; the
target has `nop` before most `mul.s`). The permuter's best scored 1270 under the project default.

Source changes, measured with the app's judge-worker, confirmed by the app's `suggest` (matched, 0):

- `-g` added, with the radius-squared term computed before the other squared length: 395.
- That term in a new local (`c = ... - arg1;`) instead of back into the parameter: 395 -> 200
  (library `self_update_local_split`).
- The final `if (dot > vv) { return 1; } return 0;` written `if (dot <= vv)`: 200 -> 0 (the target has
  `c.le.s dot, vv; bc1t`; the best had the test the wrong way round). Rule `float_return_test_complement`.

Failed: `dot > vv` with the returns exchanged (`bc1f`, 570); the sum written inline in the discriminant (835); the
product stored back into `vv` (425).

One function; the scores are exact judge results.
