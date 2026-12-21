---
title: IDO sin-table float literals and same-type left-operand cast order
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-21
---

## Function and compiler

`aero-fighters-assaul` `func_803003A4` (95 instructions, 380 bytes), a table-based `sinf` routine compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (same codegen observed under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`).

## Source changes and measured results (`fast_judge.py` and app `compile_and_diff`)

1. **Saved best -> float literals + clean `while` loops (`345 -> 85`):**
   Replaced `extern f32 D_80344E34/38/3C` (with `volatile f32 D_80348244`, `__base_D_80344E38`, `if (0) {}` / `if (1) {}` fences, and `do-while` loops) with the actual `.rodata` float literals (`1.5707964f`, `3.1415927f`, `10.185916f`) and plain `while` loops. Because literals are immutable in IDO, `0.0f` stayed in `$f2`, `pi/2` in `$f0`, `pi` in `$f14`, and the first 70 instructions matched byte-for-byte.
2. **Move fractional subtraction before table loads (`85 -> 45`):**
   Moving `D_80348244 -= (f32) D_80348240;` ahead of `D_80348248 = D_80348250[D_80348240];` and `D_8034824C = D_80348250[D_80348240 + 1];` fixed the cyclic float temporary allocation through `beqz $t5` (80/95 instructions exact; only 9 register diffs in the two `return` branches).
3. **Negated-left return form (`45 -> 25`):**
   Rewriting the negative branch from `return (D_80348244 * (D_80348248 - D_8034824C)) - D_80348248;` to `return -D_80348248 + D_80348244 * (D_80348248 - D_8034824C);` made the entire negative branch byte-identical (0 diffs; 90/95 instructions exact).
4. **Explicit same-type `(f32)` casts on left operands (`25 -> 0`):**
   Rewriting the positive branch from `return D_80348248 + D_80348244 * (D_8034824C - D_80348248);` to `return (f32) D_80348248 + (f32) D_80348244 * (D_8034824C - D_80348248);` prevented IDO from commuting the simpler left operands past the compound right subtrees, matching `mul.s $f8, $f4, $f10` and `add.s $f0, $f2, $f8` for a verified byte-identical match (score `0`, rev `3d7a7df2833cc880c78e`).

## Failed experiments

- `return -(D_80348248 + D_80348244 * (D_8034824C - D_80348248));`: score `345`.
- `return -D_80348248 - D_80348244 * (D_8034824C - D_80348248);`: score `125`.
- Staging `D_80348248`, `D_80348244`, `D_8034824C`, or `D_8034824C - D_80348248` into block-local `f32` variables in the positive branch: unchanged (`25` or `30`).
- Casting only the multiply operand `(f32) D_80348244 * (f32) (D_8034824C - D_80348248)`: score `5` (only `add.s` operands still swapped).
- Adding `0.0f` (`(D_80348248 + 0.0f) + ...`) also scored `0` by the same tree-complexity mechanism, but `(f32)` same-type casts are cleaner and carry no extra runtime operation.

## Scope of evidence

Observed on one function (`func_803003A4`) under both `ido-7.1` and `ido-5.3` `-O2 -mips2`. Compiler explanation (that same-type `(f32)` casts raise left-operand complexity and suppress operand commutation in IDO `cfe`/`uopt`) is a hypothesis not confirmed in compiler source. Added as Rust-only `decomp-repair` family `ido_float_left_cast_order` (`RetroReversing/decomp-repair#3743`).
