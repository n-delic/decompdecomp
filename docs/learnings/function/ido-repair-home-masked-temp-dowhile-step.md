---
title: IDO 5.3 __repair_home masked temp inline and do-while step temp collapse
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-18
---

## What the function looked like and the exact compiler and flags

An N64 70-instruction audio emitter cleanup function (`func_802020D4`) whose saved best sat at score 190 under the project's default `ido-7.1` profile and score 135 under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`.

The target assembly had two IDO 5.3 signatures:
1. A narrow `u8` parameter prologue (`andi $s5, $a0, 0xFF` before `sw $ra`, plus `sw $a0, 0x30($sp)`).
2. Explicit `andi $t1, $s1, 0xFF; or $s1, $t1, $zero` and `andi $t2, $s0, 0xFF; slt $at, $t2, $v1; bnez $at, ...; or $s0, $t2, $zero` in the loop tail (IDO 7.1 folds these into in-place `andi` and drops the delay-slot move).

The saved best used `int *__repair_home0 = &arg0; temp_s5 = (*__repair_home0) & 0xFF;` on an `s32 arg0` parameter (which placed `andi $s5, $a0, 0xFF` after `sw $a0, 0x30($sp)`), plus an m2c do-while loop-tail temporary (`temp_t2 = (var_s0 + 1) & 0xFF; goto dummy_label_28047; dummy_label_28047: ; var_s0 = temp_t2; } while (temp_t2 < (s32)gNumEmitters);`).

## The source change, and the measured result before and after

Measured with `fast_judge` (exact judge) under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`:

- Starting saved best (`__repair_home0` + `temp_s5` + `temp_t2` + `dummy_label`): **135** (190 under `ido-7.1`).
- Dropping `__repair_home0` and narrowing `arg0` to `u8` alone (`home_pointer_narrow_param` before the fix): **260** (regression because `temp_s5 = arg0 & 0xFF;` remained).
- Dropping `__repair_home0`, narrowing `arg0` to `u8`, and inlining `temp_s5` -> `arg0` together (`home_pointer_narrow_param` combined child): **25**.
- Collapsing the do-while loop-tail step temp `temp_t2` into `var_s0` (`do_while_step_temp_collapse`, with or without stripping `goto dummy_label_28047`): **0** (byte-identical).
- Clean typed rewrite (`Emitter *gEmitterPool`, `u8 arg0`, `u8 i, count`, `for (i = 0, count = 0; i < gNumEmitters; i++)`): **10** with `u8 count = 0; for (i = 0; ...)` (only `$s0`/`$s1` zero-init swap) -> **0** with `for (i = 0, count = 0; ...)`.

Automated in `RetroReversing/decomp-repair` PR #3619:
- Extended `home_pointer_narrow_param` so the `__repair_homeN` path emits the combined masked-temp inline child (matching `offset_home_variants`).
- Added `do_while_step_temp_collapse` to collapse `temp = <rhs>; [optional goto/label fence] var = temp; } while (temp <op> bound);` into `var`.

## Failed experiments that would otherwise be repeated

- Narrowing `s32 arg0` -> `u8 arg0` and dropping `__repair_home0` without also inlining `temp_s5 = arg0 & 0xFF;` regresses 135 -> 260 under `ido-5.3`.
- Stripping `goto dummy_label_28047;` alone on the 25-score seed without collapsing `temp_t2` regresses 25 -> 50.
- Retyping `var_s0`/`var_s1` to `u8` while keeping raw `(gEmitterPool + (var_s0 * 0xB4))` pointer arithmetic regresses 25 -> 220 (without struct typing).

## What is controlled evidence and what is one function

- Controlled ablation on one function (`func_802020D4`, IDO 5.3 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`), reproducing 135 -> 25 -> 0 through `decomprepair run home_pointer_narrow_param` followed by `decomprepair run do_while_step_temp_collapse`.
