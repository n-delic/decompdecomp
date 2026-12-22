---
title: a float vector copy loaded last field first, flag store ahead of the float stores (20 -> 0)
kind: finding
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

A 49-instruction N64 effect update, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g` (8 of its 8 nearest matched
neighbours use `-g`; without it the saved best scored 280). Two rows were left: the float loads' offsets sat in the wrong
registers (`lwc1 $f0, 0x38` wanted, `0x3c` there).

The source loaded `c, b, flags, a`, stored `flags >> 1 & 1` and then stored `a, b, c`. Loading in store order (`a, b, c,
flags`) **and** moving the integer store below the three float stores is exact (judged 0, `fast_judge.py`, then saved in
the app). Each half alone does not help: the reorder alone scores 30, the store move alone stays 20, and moving the
`flags` load first scores 60.

Failed: spelling the copies with no float locals (60); five other statement orders of the same block (30-60).

Controlled: the measurements above on one function. That local-alloc hands the three float locals `$f0/$f2/$f4` by their
live lengths is a hypothesis; the dumps were not read. decomp-repair rule `float_vector_loads_in_store_order` (#4515)
emits the pair as one child.
