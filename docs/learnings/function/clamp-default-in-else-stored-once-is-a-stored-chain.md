---
title: A default-in-else clamp stored once is a chain of stores
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags: a 114-instruction world-to-screen projection
in an N64 racing game, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`. It clamps two float coordinates to `s16` and
stores each with one `sh`; the target holds both clamped values in `$v0` (`j L; li $v0,-0x8000` / `bc1t L; li
$v0,0x7fff` / `mfc1 $v0`, then `sh $v0,0($s1)`). The saved best (20, from autopilot) had m2c's form for the first
coordinate, `if (x < -32768.0f) { v = -0x8000; } else { v = 0x7FFF; if (!(x > 32767.0f)) { v = (s32) x; } }` and a
fenced `do { *(s16 *)p = (s16) v; } while (0);`, and the second coordinate already as an `if / else if / else` storing
in each arm. The only rows left were the first value in `$v1`.

The source change, and the measured result before and after (scores, the judge used): write the first clamp like the
second, the store in each arm (`if (x < -32768.0f) *p = (s16) -0x8000; else if (x > 32767.0f) *p = (s16) 0x7FFF; else
*p = (s16) (s32) x;`), with no fence and no local: 20 -> 0 (fast_judge and the app's judge). Reading `sp20[0]` (the
stored copy) instead of the float temporary in the tests is also 0. Hypothesis, not checked in the compiler's source:
the local is one pseudo set in three blocks (global.c gives it `$v1`), while a store per arm keeps each value
block-local in `$v0`, and the final jump pass cross-jumps the three `sh` back into one. decomp-repair rule
`clamp_default_store_arms` (PR #4011) makes this child from the fenced, braced and bare store forms.

Failed experiments that would otherwise be repeated: the fence removed alone (40); both clamps through one shared local
as `else if` chains, each stored once (55); both as conditional expressions stored directly (40, or 55 reading
`sp20[0]`). An earlier agent's separate-`if`s clamp scored 1650. None of `conditional_store_arms`,
`carried_store_arms`, `inverted_clamp_store_arms`, `clamp_store_helper` or `clamp_chain_expression` proposes a child on
this shape.

What is controlled evidence and what is one function: one function; the two clamps in it are a within-function
control (the one already written as the stored chain had the target's registers).
