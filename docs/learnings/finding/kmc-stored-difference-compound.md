---
title: KMC GCC 2.7.2 computes `G -= n; v = G;` in the loaded register and copies it
kind: finding
compiler: gcc-2.7.2-kmc
evidence: observation
date: 2026-12-22
---

An 18-instruction N64 heap allocator, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. The target's first arm is
`lw $v0; subu $v0, $v0, $a0; move $a1, $v0; sw $a1`: the result is made in the loaded value's register and copied.

`v = G - n; G = v;` computes straight into v's register and has no copy. `G -= n; v = G;` gives the copy: 105 -> 0
(the app's judge). Before that, m2c's `v = (s32) &G[0]; G[0] = v + n;` had to read `v = G[0];` (225 -> 105).

Failed: giving the two words their own scalar externs, written plainly, scored 1020 (each use then has its own
`lui`/`%lo` pair); `G[]` externs or a pointer local are needed for the `lui; addiu; 0($reg)` form.

One function. Repairs: decomp-repair `stored_difference_as_compound` and `m2c_address_of_loaded_global` (PR 4499).
