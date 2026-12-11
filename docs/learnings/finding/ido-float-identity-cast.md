---
title: IDO 7.1 float 1.0f identity fold avoided by (f32)1.0 cast
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
---

## Symptom and compiler

On `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`, `func_8029F9FC` (46 instructions, `aero-fighters-assaul`) loads `255.0f` into `$f0` and `1.0f` (`lui $at, 0x3f80; mtc1 $at, $f6`) into `$f6`, then multiplies `mul.s $f8, $f6, $f0` (`one * 255.0f`) without folding the multiply by `1.0f`.

The saved best (score 5) used `one = 1.0f; c = (s16)(255.0f * one);`, which avoided folding but emitted `mul.s $f8, $f0, $f6` with swapped operands (1 register row).

Hypothesis (not confirmed in IDO source, which is proprietary): IDO 7.1 `-O2` folds `one * K` when `one` is assigned a `float` literal `1.0f`, whereas assigning a `double` literal cast to `f32` (`one = (f32)1.0;`) prevents the identity fold while preserving the left-operand order `mul.s $f8, $f6, $f0`.

## Source change and measured result

On `func_8029F9FC` (exact judge: `fast_judge.py` and app `compile_and_diff`, revision `adeadcd1300275e33947`):

- Before (`best.c`): `one = 1.0f;` and `c = (s16)(255.0f * one);` -> score **5** (1 `mul.s` operand-order row).
- Swapping operands alone (`one = 1.0f;` and `c = (s16)(one * 255.0f);`) -> score **1740** (IDO folded `1.0f * 255.0f` to `trunc.w.s $f6, $f0`).
- Combined change (`one = (f32)1.0;` and `c = (s16)(one * 255.0f);`) -> score **0** (byte-identical, 46 instructions).

Automated as Rust-only `decomp-repair` family `ido_float_identity_cast` (RetroReversing/decomp-repair#2878), which jointly rewrites `var = 1.0f;` -> `var = (f32)1.0;` and `K * var` -> `var * K` (or casts `1.0f` alone when `var * K` is already on the left).

## Failed experiments

All tested with `fast_judge.py` under the exact profile above on `func_8029F9FC`:
- `one = 1.0f; c = (s16)(one * 255.0f);` -> 1740 (folded).
- `f32 k = 255.0f; one = 1.0f; c = (s16)(one * k);` / `1.0f * k` -> 1740 (folded); `k * one` -> 5.
- `one *= 255.0f;`, `struct { f32 a; } s; s.a = 1.0f;`, `union { f32 f; u32 u; } u; u.f = 1.0f;`, `register f32 one = 1.0f;`, `const f32 one = 1.0f;`, `s32 one = 1; (f32)one * 255.0f` -> 1740 (all folded).
- `if (0) { one = arg1; }`, `one = (arg0 != 0) ? 1.0f : 1.0f;`, `do { one = 1.0f; } while (0);` -> 10.
- `f64 d = 1.0; one = (f32)d;` -> 430 (double load/convert).

## Scope of evidence

One function (`func_8029F9FC`, `aero-fighters-assaul`) with controlled single-variable comparisons against `best.c` under the exact IDO 7.1 judge.
