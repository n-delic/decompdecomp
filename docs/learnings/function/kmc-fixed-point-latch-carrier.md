---
title: Split a fixed-point latch and reuse the dead guard local
kind: function
compiler: KMC GCC 2.7.2
evidence: verified
date: 2026-12-05
---

An N64 function compared a loaded fixed-point word against a lower bound and decremented a signed angle until the comparison reached its limit. The target copied the word out of the first guard's register, then shifted that copy for the decrement-loop latch in the guard branch's delay slot. The original source used the same word local for both expressions.

The exact profile was `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O1 -g`. Split the loaded word and the first latch copy by introducing a scoped `s32` for the latch. After both adjustment loops, the original guard local is dead. Give that local the final angle, then copy it into the signed halfword call argument. Both source assignments carry values used by the original program.

Splitting the guard and latch alone retained the linked score of 110. Combining it with reuse of the dead guard local produced 0. The Rust-only `fixed_point_latch_carrier` family reproduced the result in an isolated replay. The compiler's allocation response to the local reuse remains a hypothesis.
