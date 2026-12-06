---
title: loop shadow counter drop
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-06
---

A 48-instruction slot-search loop (`rugrats-in-paris/func_80123720_raw_slot_01`) built with KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The function was recorded under the default `-O2` flags (score 465), while 9 of its
10 nearest deciding matched neighbours used `-O2 -g` (the target epilogue `addiu $sp, $sp, 0x48; jr $ra; nop` is `-g`
output; under `-g` the saved best already dropped to 305).

The remaining 305 under `-g` (and 305 of the 465 under `-O2`) came from m2c's loop-carried shadow variable:
`var_s1 = var_v0 = 0; for (;;) { ... var_v0 ... var_s1 += 1; if ((u32)(var_s1 & 0xFFFF) >= 4U) { return -1; } var_v0 = var_s1; continue; break; }`.
Keeping `var_v0` forced an extra `move $v0, $zero` before the loop and `move $v0, $s1` in the branch delay slot instead
of `andi $v0, $s1, 0xffff`. Rewriting the loop without `var_v0` as `for (var_s1 = 0; var_s1 < 4; var_s1++)` dropped
default `-O2` from 465 to 160 and matched byte-identically (score 0) under `-O2 -g`.

Before and after: 465 -> 160 under `-O2`, 305 -> 0 under `-O2 -g` (applied via `compiler_experiments` + `suggest`).

Evidence: one function; none of the 1,489 declared `decomp-repair` families eliminated `var_v0`, so `loop_shadow_counter_drop`
was added as a Rust-only family in `RetroReversing/decomp-repair#2663`.
