---
title: IDO 7.1 guarded float-literal multiply pin and same-line store packing
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-14
---

### Symptom and compiler
On `aero-fighters-assaul/func_8031CE0C` (37 instructions, N64, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), the target computes `(s16)(1.0f * 255.0f)` without constant-folding:
`lui $at, 0x3f80; mtc1 $at, $ft2; lui $at, 0x437f; mtc1 $at, $ft3; ... mul.s $ft4, $ft2, $ft3; trunc.w.s $ft5, $ft4`.
It also allocates `$v1 = 0x20`, `$a1 = 1`, `$t7 = 0x18D`, `$t8 = 0xC` while emitting `sh $t8, 0xA6($a0)` before `sh $t7, 0x9C($a0)`.

### Source change and measured result
Measured with `fast_judge.py` and confirmed byte-identical with `setup.py try` (`compile_and_diff`):
1. Putting the 5 halfword stores (`0x98`, `0x9A`, `0x9C`, `0xA6`, `0xA4`) on one source line (matching neighbouring functions' macro-expanded style) with `0x98`/`0x9A` before `0x9C`/`0xA6`/`0xA4` and removing `__repair_narrow_0` dropped the saved best from **100 -> 20**, leaving only `lui $at, 0x3f80` and `lui $at, 0x437f` swapped.
2. Replacing assignment-pinned `1.0f * (b = 255.0f)` (or `(__repair_pin_0 = 1.0f) * (__repair_pin_1 = 255.0f)`) with `f32 a; if (1) { a = 1.0f; }` at the start of the function body and `(s32)(a * 255.0f)` dropped **20 -> 0** (byte-identical match).

### Failed experiments
- Plain `1.0f * 255.0f` or `f32 a = 1.0f; f32 b = 255.0f; a * b`: IDO 7.1 constant-folds the multiply to `255.0f`, dropping `lui 0x3f80`, `mtc1`, and `mul.s` (score 1560).
- `(a = 1.0f) * 255.0f` or `255.0f * (a = 1.0f)`: IDO 7.1 still folds `1.0f * x` away (score 1390).
- `1.0f * (b = 255.0f)`, `(b = 255.0f) * 1.0f`, or `(__repair_pin_0 = 1.0f) * (__repair_pin_1 = 255.0f)`: prevents folding, but IDO evaluates the assigned operand (`255.0f`) first and loads `0x437f` into `$f8` before `0x3f80` into `$f10` (score 20).
- Placing `if (1) { a = 1.0f; }` after `0x64 = D_803477BC` fixed the `0x3f80`/`0x437f` order, but prevented `10.0f` (`0x4120`) from hoisting ahead of `0x0 = 6` and `D_803477BC` (score 120). Placing `if (1) { a = 1.0f; }` at the very start of the body kept `10.0f` hoisted and matched at **0**.

### Automation and scope
- Implemented as Rust-only `decomp-repair` family `guarded_float_mul_pin` (PR RetroReversing/decomp-repair#3349), verified via `decomprepair run guarded_float_mul_pin` dropping the score-20 seed to **0** in one step.
- Single-function observation on `aero-fighters-assaul/func_8031CE0C` (`ido-7.1 -O2`); the compiler's internal reason for not folding `if (1) { a = 1.0f; }` while folding `a = 1.0f;` is a hypothesis (no IDO source).
