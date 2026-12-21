---
title: IDO -O2 callee s32 prototype forces stack round-trip instead of mfc1 for float arg
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

## Symptom and compiler
N64 vehicle update function `func_802B3AC0` (`updateVehicleRotorsAndBank`, 132 instructions, `aero-fighters-assaul`), built with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

The saved best (score 402) declared `void mtxRotateAxis(f32 *, s32, s32);` and passed float values via pointer bitcasts (`mtxRotateAxis(mtx, *(s32 *)&sp28[3], 122);` and `sp28[0] = (var_fa0 * -50.0f) * D_80341640[0]; mtxRotateAxis(mtx, *(s32 *)&sp28[0], 0x78);`). Under MIPS O32 ABI, a float parameter after a leading pointer parameter is passed in `$a1` (`mfc1 $a1, $f10` or `lw $a1, off($sp)` if spilled). Because the prototype said `s32` and the call used `*(s32 *)&sp28[0]`, IDO emitted a stack round-trip (`swc1` + `lw`) instead of `mfc1 $a1, $f10`.

## Source change and measured result
Judged with `fast_judge.py` and confirmed via `setup.py try` (`compile_and_diff`, rev `eb8feb82de894595de41`):

1. **Retype callee prototype + drop bitcasts + inline dead store** (`decomp-repair` `callee_bitcast_float_arg`, PR #3767): change `void mtxRotateAxis(f32 *, s32, s32);` to `void mtxRotateAxis(f32 *, f32, s32);` (or `u8`), pass `sp28[3]` directly, and inline `sp28[0] = (var_fa0 * -50.0f) * D_80341640[0];` into `mtxRotateAxis(mtx, (var_fa0 * -50.0f) * D_80341640[0], 0x78);`: **402 -> 2** (only `var_fa0` spill offset `0x24($sp)` vs `0x38($sp)` remained).
2. **Swap scalar declarations across `sp28[4]`** (`decomp-repair` `scalar_slot_swap`): swap `f32 temp_fv1;` and `f32 var_fa0;` in place across `f32 sp28[4];` so `var_fa0` takes the `0x38($sp)` home slot while `sp28[4]` stays at `0x28..0x37`: **2 -> 0** (exact 132 instructions).

## Failed experiments
- Rewriting `sp28[4]` into four separate `f32` locals (`angle`, `x`, `y`, `z`) shifted stack offsets and float register allocation (90).
- Moving `var_fa0` above `sp28[4]` without swapping `temp_fv1` below `sp28[4]` shifted `sp28[4]` down by 4 bytes (17).
- Earlier sessions tried block-local `f32` temps and `*(s32 *)&tmp` bitcasts without fixing the `mtxRotateAxis` prototype (410-452, frame grew to `0x88`).

## Scope
One function (`func_802B3AC0`), confirming the caller-side counterpart to `bitcast_float_param_retype`. Automated in `RetroReversing/decomp-repair` as `callee_bitcast_float_arg` (verified `402 -> 2 -> 0` with `scalar_slot_swap`).
