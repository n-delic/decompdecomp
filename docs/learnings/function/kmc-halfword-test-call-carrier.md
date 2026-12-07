---
title: Separate a signed halfword sentinel test from a shifted call carrier
kind: function
compiler: KMC GCC 2.7.2
evidence: verified
date: 2026-12-05
---

Two switch cases in an N64 function loaded an unsigned halfword, compared its signed value against two sentinels, and then called a helper while walking a chain. The target shifted the loaded word, copied that word for the call loop, and used a separate arithmetic right shift for the entry comparisons. The entry cases had the same register pattern.

The exact profile was `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1 -g`. For each case, shift the unsigned halfword left by 16 into a signed word. Initialize a distinct block-local `s16` from the arithmetic right shift, then copy the unchanged shifted word into the loop's carrier. Use the `s16` for both sentinel comparisons. The loop's right shift and later updates remain in their original positions.

The linked judge improved from 150 to 0. Copying the carrier before declaring the separate signed test scored 220. The paired Rust-only `case_halfword_test_and_carrier` repair reproduced the exact result in an independent replay. The influence of the source ordering on allocation remains a hypothesis.
