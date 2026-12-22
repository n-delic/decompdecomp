---
title: A countdown after a zero test reads the field in the test and ends in X-- (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc
evidence: observation
date: 2026-12-22
---

One 227-instruction N64 sound update, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. m2c split its trailing countdown around the
gotos GCC's jump threading leaves (`t = X; v = t - 1; if (t == 0) { ..; goto after; } goto store; } after: u = X;
v = u - 1; if (u != 0) { store: X = v; }`): three register rows ($v1 for the target's $v0), score 15.

The source: `if (range && X == 0) { .. } if (X != 0) { X--; }`. Score 0. decomp-repair rule
`threaded_countdown_goto_decrement`.

Measured on the same function:
- Without `-g` the goto form scores 175 and the structured form 160 (the epilogue's `jr $ra` delay slot).
- Keeping the test on a temporary (`t = X; if (t == 0)`) with the structured tail: 210, the branch is not threaded past
  the reload and `addiu` does not fill its slot.
- `t = X; if (t != 0) { t--; X = t; }` for the tail: 210.

One function; the passes responsible were not traced.
