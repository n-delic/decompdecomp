---
title: A field reloaded after a store is m2c's local sum written after that store (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 92-instruction N64 car-physics step (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`) that splits a force
(`0x468`) between two fields (`0x400`, `0x404`) in three arms. In the last arm the target loads `0x468` twice and
`0x80` again although that value is already in a register:
`lwc1 $f6,0x468; mul; div; lwc1 $f4,0x468; lwc1 $f0,0x80; mul; div; ...`. The saved m2c draft (170) loaded `0x468` once.
A second arm had its `0x404 = 0.0f` store above the `0x400` update where the target stores it after the add.

The source change, and the measured result before and after (scores, the judge used):

1. m2c wrote `v = p->404 + p->468 * p->80 / t; p->400 = p->400 + p->468 * t1 / t; p->404 = v;`. Writing the
   `0x400` update first and the local's sum after it (`p->400 = ...; v = p->404 + ...; p->404 = v;`) makes cse drop
   the loads it held at the store, so `0x468` and `0x80` are read again, as in the target: 170 -> 60
   (`fast_judge.py`, the app's judge). decomp-repair rule `store_before_local_sum` (#4098).
2. The `do { } while (0)` fence a search had put around the other arm's `0x400` update removed: 60 -> 0, recorded
   by the app. The library's `explicit_loop_backedge` finds this from the 60 state; alone (from 170) it is 260.

Failed experiments that would otherwise be repeated:

- The library's 700 children of the 170 best (prove_chain, `--max-judged 0`): none improves.
  `diff_guided_store_slide` slides only statements whose store offset is in the diff rows; here the statement
  that moves is the local's assignment (its rows are loads).
- Earlier clean rewrites with separate stores per arm (1205) and with two temporaries and a shared store (2650):
  far worse than the draft's goto tail, which was kept.

What is controlled evidence and what is one function:

One function. The cse behaviour (a store ends the memory equivalences cse keeps for the following loads) is the
same one that made the first arm of this function reload `0x468` after its `0x400` store, which matched as written.
