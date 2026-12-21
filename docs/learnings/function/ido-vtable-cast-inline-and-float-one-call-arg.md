---
title: IDO 7.1 cast-style vtable temp inlining and paired (f32)1.0 call argument
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

## Symptom and compiler

On `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`, `func_8029E704` (116 instructions, `aero-fighters-assaul`) stalled at saved score **442** with:

1. Missing `mfc1 $a1, $f0` before the first vtable call (`0x1B4`), where the vtable callee takes `(u8 *, f32)` with `0.0f` reused from `$f0`.
2. Reused `addiu $v1, $zero, 1` for `*(s8 *)(arg0 + 0x1B0) = 1` and `*(s16 *)(arg0 + 0x18E) = 1` where the target emitted two separate `addiu` instructions (`$t3` and `$t5`).
3. Swapped `mul.s` constant loads (`lui 0x437f` / `lui 0x3f80` vs target `lui 0x3f80` / `lui 0x437f`) from `k = 255.0f; i = (s32)(k * 1.0f);`.
4. Oversized stack frame `-0x40` vs target `-0x30` caused by extra locals (`p1`, `p2`, `tmp`, `tmp2`).
5. Register `$t4` vs target `$t5` on `addiu $t5, $zero, 1; sh $t5, 0x18E($s0)`.

## Source changes and measured results

Measured step by step with `fast_judge.py` and confirmed byte-identical in the app (`compile_and_diff`, revision `d8e2c9dc3ce506445341`):

1. Add missing `0.0f` second argument to the `0x1B4` vtable call: **442 -> 342**.
2. Retype `*(s8 *)(arg0 + 0x1B0) = 1;` to `*(u8 *)(arg0 + 0x1B0) = 1;` (unsigned byte vs signed halfword prevents IDO uopt from CSE-ing the constant `1` into one register): **342 -> 42**.
3. Rewrite `k = 255.0f; i = (s32)(k * 1.0f);` to `k = (f32)1.0; i = (s32)(k * 255.0f);` **together with** casting the earlier `1.0f` vtable call argument `(..., 3, 1.0f)` -> `(..., 3, (f32)1.0)`: **42 -> 22**.
   - Hypothesis (unconfirmed in proprietary IDO source): rewriting only the multiply regressed **42 -> 437** because IDO CSE'd the remaining `1.0f` call argument into `$f2` (`lui $at, 0x3f80; mtc1 $at, $f2; mfc1 $a2, $f2`) instead of `lui $a2, 0x3f80`.
4. Drop `p1`/`p2` (`arg0 + i` / `arg0 + i * 4` in `do { ... } while (i != 3)`) and inline `tmp`/`tmp2` into the cast-style vtable calls `((void (*)(...))(*(s32 **)(*(u8 **)(arg0 + OFF) + ...)))`, shrinking the frame `-0x40 -> -0x30`: **22 -> 10** (only 2 regalloc rows left: `$t4` vs `$t5`).
5. Move `*(s16 *)(arg0 + 0x18E) = 1;` after the `0x17A..0x180` stores so IDO allocates `$t5` for `0x18E` while scheduling it into the `mul.s` latency shadow: **10 -> 0** (byte-identical).

## Failed experiments

All tested with `fast_judge.py` under the exact profile above on `func_8029E704`:
- `k = (f32)1.0; i = (s32)(k * 255.0f);` without also casting `3, 1.0f` -> `3, (f32)1.0`: **437** (regression from 42).
- `for (i = 0; i < 3; i++)` instead of `do { ... } while (i != 3)`: **1909** (emitted `slti`/`bnez` instead of `addiu $a1, $zero, 3; bne`).
- Dropping `sp20`: **1226** (target spills `arg0 + 0x1F4` at `0x20($sp)` across `rescaleTimingPair` and `copy_matrix`).
- Reusing `sp20 = arg0 + 0x104` before `copy_matrix(arg0 + 0x108, arg1)`: **555**.
- `*(u8 *)(arg0 + 0x1B0) = 1; *(u16 *)(arg0 + 0x18E) = 1;`: **310** (both unsigned -> CSE'd back to one `addiu`).

## Permuter improvements

Updated two Rust-only `decomp-repair` modules (RetroReversing/decomp-repair#3784):
- `raw_vtable_temp_inline`: also recognize cast-style function pointer vtable calls `((ret (*)(...))(*(s32 **)((u8 *)tmp + OFF)))` in addition to `(*(ret (**)(...))...)`.
- `ido_float_identity_cast`: when rewriting `X * 1.0f` -> `(f32)1.0 * X`, also emit a combined child casting `1.0f` call arguments in the same function to `(f32)1.0`.

## Scope of evidence

One function (`func_8029E704`, `aero-fighters-assaul`) with controlled single-variable comparisons against `best.c` under the exact IDO 7.1 judge.
