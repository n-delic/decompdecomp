---
title: KMC effect set-up, one emitter record array and a callback called in each arm
kind: function
compiler: gcc-2.7.2-kmc
evidence: observation
date: 2026-12-23
---

An N64 effect set-up routine (166 instructions) over a 0xB0-byte emitter array, `gcc-2.7.2-kmc -G0 -mips3 -mgp32
-mfp32 -O2 -g`. The saved m2c draft was 2525 under the project default and 2265 under `-g` (app fast judge).

A plain typed rewrite was 30 at the first compile and 0 with a second pointer local for the record taken again after
the indirect call. From the draft, two edits are enough:

1. Every stride access (`&SYM + arg2 * 0xB0` through a local, and the four neighbouring symbols) as one record array,
   `gEffectEmitters[arg2].member`, with the draft's `M2C_UNK **` + 0x2C read as a byte offset: 595.
2. The indirect call written in each arm, through the table read, with no function-pointer local: 0. Calls in the arms
   with the pointer local kept score 515; literal arguments beside the kept local also 515.

Library: `call_into_each_arm` gives the 515 and the JSON rule `arm_callback_local_inlined` (decomp-repair #5099) the 0.
`indexed_symbol_records` folds only the neighbour symbols (1640); the rest of edit 1 is on the repair list.

This is one function; the scores are the app judge's.
