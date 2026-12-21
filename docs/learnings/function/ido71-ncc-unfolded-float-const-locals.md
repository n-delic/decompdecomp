---
title: IDO 7.1 NCC keeps div.s by 2.0f and unfolded float-constant products via f32 locals
kind: function
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

## Function and compiler profile

- Project: `aero-fighters-assaul` (N64), function `setFireBaseChanceMode2` (`0x80309A98`, 28 instructions, leaf).
- Project default compiler: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Matched compiler: `ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Target idioms:
  - `div.s $fv0, $ft1, $ft2` dividing `(f32)(gCoinPresetIndex - 1)` by `2.0f` (`0x40000000`) instead of multiplying by `0.5f`.
  - Runtime `mul.s` of `0.5f * 40.0f` and `1.0f * 20.0f`, with `40.0f` shared in `$fv1` (`$f2`) across both `mul.s` instructions.
  - `div.s` writes to `$f0` and `mul.s $f0, $f0, $f2` overwrites `$f0`.

## Source change and measured results

Measured with `fast_judge.py` and confirmed byte-identical (`score = 0`) in the app via `compiler_experiments` + `suggest`:

1. Saved best under `ido-7.1 -O2` (comma-wrapped literals): **535** (missing `div.s` by `2.0f`, folded to `* 0.5f`).
2. Plain single-expression source under `ido-7.1`, `ido-7.1-ncc`, `ido-5.3-cxx`, and `ido-6.0-tables4`: **1065** (CFE folds `0.5f * 40.0f` and `1.0f * 20.0f` and turns `/ 2.0f` into `* 0.5f`).
3. Hoisting float constants into `f32` locals under `ido-7.1-ncc -O2` with `t1 = ((f32)(gCoinPresetIndex - 1) / c) * b;`: **60** (all 28 instructions and order match; only 12 register differences because `div.s` landed in `$f10` instead of `$f0`).
4. Staging the division into a named `f32` local updated in place (`f32 t1 = (f32)(gCoinPresetIndex - 1) / 2.0f; t1 *= b;`) with `f32 t2 = 1.0f; f32 t3 = 0.5f; f32 b = 40.0f;` under `ido-7.1-ncc -O2`: **0** (byte-identical, 535 -> 0).

## Failed experiments

- `ido-7.1 -O2` with `f32` or `const f32` locals: **795** (still folds `/ 2.0f` to `* 0.5f` and drops `1.0f * 20.0f`).
- `ido-7.1 -O1` with `f32` locals: spills locals to a `0x20`-byte stack frame (`swc1`/`lwc1` on `$sp`), whereas the target is a frameless leaf.
- `ido-5.3-cxx` and `ido-6.0-tables4` on the single-expression source: **1065** (same constant folding).

## Scope of evidence

- Single-function verified match (`setFireBaseChanceMode2`, `aero-fighters-assaul`).
- Hypothesis (not confirmed in compiler source, as IDO has no public source): `ido-7.1-ncc` preserves `div.s` by `2.0f` and runtime `mul.s` of float constants when the operands come from `f32` locals, while `ido-7.1` `cfe`/`uopt` folds them even through locals.
