---
title: IDO 7.1 inner-block scalar declarations do not reserve outer frame slots
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
families: [ido_late_scalar_inner_block]
---

## Case

A 116-instruction Euler rotation-matrix builder (`func_802CF280`, N64 flight-combat game) compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The saved best (score 12) matched all 116 instructions, registers, and spill offsets (`0x40($sp)` and `0x4C($sp)`), differing only in the stack frame size (`0x68` vs target `0x58`, 12 stack rows). Eight live `f32` values were simultaneously required at the matrix-store block (`sin`/`cos` of three Euler angles plus two products `sz * sy` and `cz * sy`), yet the target frame only had room for 6 top-level `f32` slots (`0x40..0x54`) above its 4 saved float registers (`$fs0..$fs3`).

## Source change and measured result

Hypothesis (unconfirmed in proprietary IDO source): under IDO 7.1 `-O2`, every top-level declared scalar local reserves a 4-byte top-down stack slot even when kept in a register, whereas register-kept scalar locals declared inside an inner compound block `{ ... }` do not reserve outer frame slots.

1. Stripping the write-only dead-store local (`sp4C`) and single-assignment literal local (`__repair_fzero = 0.0f`), plus `*(&arg1)` and redundant `do { } while (0)` wrappers, shrank the frame from `0x68` to `0x60` (10 -> 8 top-level `f32` locals; exact judge score remained 12, 12 stack rows).
2. Moving the two late-used, non-call-assigned locals (`var_ft4`, `var_ft5`) into an inner block `{ f32 var_ft4; f32 var_ft5; ... }` starting at their first top-level statement (`if (arg2 == 0.0f)`) shrank the frame from `0x60` to `0x58` without changing any instruction, register, or spill offset: exact judge score **12 -> 0** (byte-identical, verified by `compile_and_diff`).

The Rust-only `decomp-repair` family `ido_late_scalar_inner_block` automates the combined strip + inner-block move and reaches score 0 as child 0 directly from the saved best.

## Failed experiments

- Adding `register` to `var_ft4`/`var_ft5` or all 8 locals: frame stayed `0x60`, score 12.
- Inlining `var_ft4` and `var_ft5` into the matrix store expressions (`(var_fv1 * var_fs1) * var_fs3`): IDO did not hoist the products into the `if (arg2 == 0.0f)` branch and changed saved-register allocation (score 2189–5467, frame `0x48`–`0x50`).
- Reusing parameters (`arg0`, `arg1`, `arg2`) for any pair of locals (all 65 semantically valid pairs tested): frame shrank to `0x58` but IDO kept modified parameters in saved float registers instead of spilling them to caller arg-save slots (best score 2170).
- Switching compiler/flags (`ido-7.1 -O3`: score 805, frame `0x60`; `ido-7.1 -O1`: score 19009; `ido-7.1-ncc -O2`: score 12, frame `0x60`; `ido-5.3 -O2`: score 12, frame `0x60`).

## Evidence level

One function (`func_802CF280`, N64 IDO 7.1 `-O2 -mips2 -G 0`), controlled before/after measurements on the exact judge (isolated `fast_judge` and live app `compile_and_diff`).
