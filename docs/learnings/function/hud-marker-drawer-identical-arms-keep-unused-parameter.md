---
title: hud marker drawer identical arms keep unused parameter
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

An N64 HUD marker drawer (54 instructions, three calls of one sprite drawer) under KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The target tests only `$a1`, keeps `$a0` in `$s0` and never reads it.

Source changes, judged by the app's judge under that profile:

- twin-adapted C (`if (arg0) { A; B; if (arg1) C; }`): 1030 at `-O2` without `-g`;
- guards on the second parameter, three calls, no test of the first: 402 (no `$s0`);
- the third call written in both arms of `if (arg0 != 0)` (the final jump pass merges the arms, the branch goes,
  `$s0` stays): 55, only three saved float registers exchanged;
- the first two calls inside `do { } while (0)` (loop depth weights their references, so 16000.0f and 1.0f
  outrank 26.0f): 0.

Failed experiments: empty arms, dead stores, `return`-less tests and ternaries with equal values are all deleted
before register allocation (402); arms around the first or second call, or around two calls, score 325 to 2347;
constants in named locals 325 to 665.

The identical arms and the one-shot scope are scaffolding: the original spelling is not known. Rule
`nested_guard_swap_identical_tail_arms` in decomp-repair. One function, not a controlled experiment.
