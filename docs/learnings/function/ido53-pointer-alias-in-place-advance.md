---
title: IDO 5.3 s16 sign-extension fingerprint and in-place pointer advance (p += 2; *p =) over early alias
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-17
families: pointer_alias_in_place_advance
---

What the function (or case) looked like and the exact compiler and flags:

A 56-instruction N64 random-vector table initializer (`func_8031F694` in `aero-fighters-assaul`) whose project default compiler is `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
The saved best under `ido-7.1` stalled at score 70 (2 register diffs + 2 reordered):
- Target emitted `addiu $s0, $s0, 1; sll $t9, $s0, 16; sra $s0, $t9, 16`, whereas `ido-7.1` folded the `s16` sign-extension in place (`sll $s0, $s0, 16; sra $s0, $s0, 16`) — the `ido-5.3` `s16` sign-extension fingerprint.
- Target scheduled `addiu $s2, $s1, 8` between the second and third `jal func_8023499C` calls (storing `swc1 $f8, ($s2)` in the `bnez` delay slot), whereas the saved best computed `q = p + 2;` before `p[0] = v;`, scheduling `addiu $s2, $s1, 8` before the second `jal`.

The source change, and the measured result before and after (scores, the judge used):

Scored with the app's exact judge (`fast_judge.py` / `compiler_experiments` + `suggest`):
- Saved best (`q = p + 2; p[0] = v; p[1] = ...; *q = ...;`) under `ido-7.1`: score 70 (2 regalloc, 2 reordered).
- Same source under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`: score 60 (0 regalloc, 2 reordered — `addiu $s2, $s1, 8` before 2nd `jal`).
- Replacing early `q = p + 2; ... *q = ...;` with in-place `p += 2; *p = ...;` after `p[1] = ...;` under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`: **score 0** (exact match, verified via `suggest` in the running app).
- Verified `decomprepair run pointer_alias_in_place_advance` on the starting `best.c` emits 1 child that judges at score **0** under `ido-5.3`.

Failed experiments that would otherwise be repeated:

- Sinking `q = p + 2;` to just before `*q = ...;` (keeping a separate alias variable `q`) scored 350 under `ido-5.3`: IDO folded `q = p + 2; *q = ...;` into `move $s2, $s1` before the 2nd `jal` and `swc1 $f8, 8($s2)` at the end.
- Placing `q = p + 2;` right after `p[0] = v;` (before `p[1]`) scored 120 under `ido-5.3`: `swc1 $f16, ($s1)` moved before the 2nd `jal` and `addiu $s2, $s1, 8` filled the 2nd `jal` delay slot.
- Splitting the second call result into a temporary (`v = func_8023499C(); q = p + 2; p[1] = (v - half) * two;` and `v = func_8023499C() - half; q = p + 2; p[1] = v * two;`) and `*(&p[2]) = ...` all normalized to the same 350 codegen.
- Typed `Vec3 D_80349440[]` or `f32 D_80349440[][3]` with `0.5f`/`2.0f` literals scored 1861 (or 518 with `two`/`half` locals); `*p++` scored 2480.

What is controlled evidence and what is one function:

- Controlled observation: `sll $t9, $s0, 16; sra $s0, $t9, 16` confirms `ido-5.3` over `ido-7.1` (eliminating both register diffs on the unchanged source, 70 -> 60).
- Single-function verified repair: rewriting `q = p + 2; ... *q = ...` to in-place `p += 2; *p = ...` after the last use of `p` closes 60 -> 0 under `ido-5.3` and is generalized into the Rust-only `decomp-repair` family `pointer_alias_in_place_advance`.
