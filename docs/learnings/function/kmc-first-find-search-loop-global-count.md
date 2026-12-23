---
title: A nearest-candidate search as a for over the global count, no dead inits, the distance written in each arm (KMC GCC 2.7.2 -g)
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function looked like: a 52-instruction leaf searching a pointer table for the nearest entry above a float,
with a `found` flag and `bnel`/`sub.s` in the delay slot, a frame of 8 bytes that nothing uses, and an empty delay
slot after `jr $ra` (so `-g`). KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`.

The source change (app judge, from a saved best of 1630):

- `n = G; if (n != 0) { do { ..; i++; } while (i < n); }` as `for (i = 0; i < G; i++)` (1630 -> 1165);
- the `idx = 0;` and `best = 0.0f;` ahead of the loop removed, both only read when `found` is set (-> 660);
- `d = p->v - x;` written out in the `found == 0` arm, the `else if` test and its arm (-> 250);
- `idx = ...;` before `found = 1;` (-> 0).

Without `-g` the same C scores 160: only the epilogue differs (`jr $ra` with `addiu $sp` in its slot).

Failed: keeping the count in a local with the `for` scores 115. The library's chain stalled at 555 before the three
rules (`guarded_count_global_for`, `first_find_dead_init`, `first_find_compare_temp_inline`, decomp-repair #4863);
with them `statement_slide` finishes it. All measured on this one function.
