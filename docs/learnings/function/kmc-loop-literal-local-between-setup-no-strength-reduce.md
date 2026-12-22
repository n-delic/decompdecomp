---
title: an unreduced record-clear loop is -fno-strength-reduce, and its stored literal is a local set between the two setup assignments (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -fno-strength-reduce
evidence: verified
date: 2026-12-22
families: loop_literal_local_between
---

What the function (or case) looked like and the exact compiler and flags:

The function is a 15-instruction N64 leaf. Starting at `arg + 0x154`, it clears 11 records of 0x1C bytes: it stores `0` at `0x10` and at `-4` of a pointer, and `-1` at `0`. The project's profile is KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. The target keeps one pointer stepped by 0x1C in the branch's delay slot: `move $v1, $zero; li $a1, -1; addiu $a0, $a0, 0x154`, then the loop. Under `-O2`, every spelling of the loop got two extra instructions from loop.c's strength reduction: a second giv pointer (`addiu $v1, $a0, 0x154`, with the base at 0x150) and its own `addiu ..., 0x1c` step. The m2c draft, typed record pointers and record index forms all scored 380 to 1540. The fenced saved best scored 100.

The source change, and the measured result before and after (scores, the judge used):

All scores are from the app's exact judge (`fast_judge.py`, then the app's `compiler_experiments` trial).
- m2c draft (`i = 0; p = arg0 + 0x154; do { ...; *(s32 *)p = -1; p += 0x1C; } while (...)`): `-O2` 680, `-O2 -fno-strength-reduce` 20, `-O1` 20, `-O1 -fschedule-insns -fschedule-insns2` 20. The only remaining row is `li -1` after the pointer's add: loop.c hoists the literal to the end of the preheader.
- The literal held in a local, `s32 neg;`, with `i = 0; neg = -1; p = arg0 + 0x154;`: **0** under `-O2 -fno-strength-reduce` and under both `-O1` profiles. Applied as the per-function profile `-O2 -fno-strength-reduce` (trial plus `suggest`).
- Where the setter goes matters: above both assignments 60, after both 20, between them 0. A block-scoped `{ s32 neg = -1; p = ...; do ... }` between them is also 0.

Failed experiments that would otherwise be repeated:

Under `-O2`, no source shape removed the second giv: a `s32 *` cursor (680), a record pointer starting at 0x150 (380) and a record index `p[i].f` (1540). The fences in the saved best (`do { } while (0)` around the pointer's step) only brought it to 100. Before you spell an unreduced loop, read the target for strength reduction: one pointer with constant offsets and one step means `-fno-strength-reduce` (or `-O1`).

What is controlled evidence and what is one function:

One function. Stores written in field-offset order (`-4`, `0`, `0x10`) scored 30 under both profiles, so the target's store order is the source's, not the scheduler's. That fits `-O1` and `-O2 -fno-strength-reduce` equally well. decomp-repair rule `loop_literal_local_between` (#4039) proposes the setter between the two assignments. The app's profile hypotheses never add `-fno-strength-reduce` (repair list 1797898882-855d).
