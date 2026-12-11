---
title: ido temp store past chained constant stores
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

An N64 C++ constructor (`func_802D18E0`, 53 instructions) compiled with
`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
The saved best (score 10) staged a float global load in a user local `f32 temp_copy;`
across a scalar zero store and a chained constant float store before storing it:

```c
f32 temp_copy;
...
*(f32 *)((s8 *)arg0 + 0xB4) = D_80342BB0;
*(f32 *)((s8 *)arg0 + 0xB8) = 0.0f;
temp_copy = D_80342BB4;
*(s16 *)((s8 *)arg0 + 0xC4) = 0;
*(f32 *)((s8 *)arg0 + 0xCC) = *(f32 *)((s8 *)arg0 + 0xD0) = 0.0f;
*(f32 *)((s8 *)arg0 + 0xBC) = temp_copy;
```

Hypothesis (not confirmed in IDO source): keeping `D_80342BB4` in a user local `temp_copy`
caused IDO's register allocator to assign `$f2` instead of the expression temporary `$f6`
(2 regalloc rows: `lwc1 $f6` vs `$f2`, `swc1 $f6` vs `$f2`).

The source change, and the measured result before and after (scores, the judge used):

Removing `f32 temp_copy;` and hoisting the store to the load site (before the intervening
constant stores):

```c
*(f32 *)((s8 *)arg0 + 0xB4) = D_80342BB0;
*(f32 *)((s8 *)arg0 + 0xB8) = 0.0f;
*(f32 *)((s8 *)arg0 + 0xBC) = D_80342BB4;
*(s16 *)((s8 *)arg0 + 0xC4) = 0;
*(f32 *)((s8 *)arg0 + 0xCC) = *(f32 *)((s8 *)arg0 + 0xD0) = 0.0f;
```

- Exact judge (`fast_judge.py` and app `compile_and_diff`): score 10 -> 0 (byte-identical).
- `decomp-repair` family `temp_store_past_constant_stores` missed this shape because
  `assignment()` split at the first top-level `=` and rejected the chained constant store
  `*(f32 *)((s8 *)arg0 + 0xCC) = *(f32 *)((s8 *)arg0 + 0xD0) = 0.0f;`. Fixed in
  `RetroReversing/decomp-repair#2895` so `temp_store_past_constant_stores` emits the
  score-0 child directly from the score-10 seed.

Failed experiments that would otherwise be repeated:

- Inlining `temp_copy` at the use site (keeping `0xBC` after `0xCC`/`0xD0`) with either
  `extern f32`, `extern const f32`, or float literals (`4.7123909f`, `9.8f`): 270
  (allocates `$f6` for `D_80342BB4`, but reorders `sh 0xc4` and `swc1 0xcc/0xd0` above `0xb4`).
- Using a typed struct for `arg0` with `0xBC` after `0xD0`: 270.
- Compiling under `ido-7.1-ncc` (`-O2 -mips2 -G 0 -non_shared -Wab,-r4300_mul`) with `0xBC`
  after `0xD0`: 270.
- Sliding `temp_copy = D_80342BB4;` down past the constant stores (previous sessions): 415.

What is controlled evidence and what is one function:

Single-function observation on `func_802D18E0` (N64 IDO 7.1 `-O2`), with controlled
before/after verification through both `fast_judge.py` (10 -> 0) and the live app judge
(`compile_and_diff`: byte-identical).
