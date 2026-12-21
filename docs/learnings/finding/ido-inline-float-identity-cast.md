---
title: IDO 7.1 inline (f32)1.0 * var avoids identity fold without shifting stack spills
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-21
---

## Symptom and compiler

On `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`, `func_802B1F64` (112 instructions, `aero-fighters-assaul`, later polished to `initMirroredPodPair`) had two mismatches against its saved best (score 405):

1. Two indirect virtual calls passed integer `0` to an `s32` parameter (`move $a1, $zero`) where the target emits `addiu $a1, $zero, 0` (IDO 7.1 float-zero-in-integer-register form, `f32` param + `0.0f` arg).
2. `temp_ft2 = (s32)(k255 * 1.0f);` emitted `mul.s $f6, $f0, $f4` instead of `mul.s $f6, $f4, $f0`.

Writing `1.0f * k255` causes IDO 7.1 to constant-fold the multiply by `1.0f` away (score 1695). Introducing a local `f32 one = (f32)1.0; temp_ft2 = (s32)(one * k255);` (the existing `ido_float_identity_cast` pattern) fixed the `mul.s` operand order but shifted the 4 stack spill offsets by 4 bytes (`0x18..0x24($sp)` instead of `0x1c..0x28($sp)`, score 8).

Hypothesis (not confirmed in IDO source, which is proprietary): casting the double literal `1.0` inline (`(f32)1.0 * k255`) prevents IDO 7.1's `1.0f` identity fold while keeping `1.0f` as the left operand of `mul.s` and avoiding the extra local's stack-slot shift.

## Source change and measured result

Measured with `fast_judge.py` and confirmed with app `compile_and_diff` (rev `2120366599f17d1c8cc4`):

- Baseline (`best.c`): score **405** (2 `addiu $a1, $zero, 0` vs `move`, 1 `mul.s` operand swap).
- Retype both indirect calls' 2nd param/arg `s32`/`0` -> `f32`/`0.0f` (`cand3.c`): **405 -> 5** (1 `mul.s` operand-order row).
- Add local `f32 one = (f32)1.0; one * k255` (`cand4.c`): **5 -> 8** (8 stack-offset rows).
- Inline `(f32)1.0 * k255` with no extra local (`cand1.c`): **5 -> 0** (byte-identical, 112 instructions).

Automated by extending Rust-only `decomp-repair` family `ido_float_identity_cast` (RetroReversing/decomp-repair#3766) to also rewrite inline `X * 1.0f` -> `(f32)1.0 * X` and `1.0f * X` -> `(f32)1.0 * X` without adding a local. Verified that `decomprepair run ido_float_identity_cast` on `cand3.c` emits the exact 0-score source.

## Scope of evidence

Controlled single-variable comparison on one function (`func_802B1F64`, `aero-fighters-assaul`) under the exact IDO 7.1 judge.
