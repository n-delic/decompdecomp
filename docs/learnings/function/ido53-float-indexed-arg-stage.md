---
title: ido53 float indexed arg stage
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-18
---

What the function (or case) looked like and the exact compiler and flags:
`func_802FA5F0` (302 instructions) in `aero-fighters-assaul` was stuck at score 282 under `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` and score 212 under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (the profile of its 3 deciding matched neighbours). It copies a 7-word float table from `D_80328F54` onto the stack (`sp60`), passes `sp60[D_80348B9F]` as the 3rd argument (`$a2`) to `func_803036F8`, initializes a 4x4 matrix at `sp88`, and copies it to `*(u8 **)arg0 + 0x4DD4` via `copy_matrix`.

The source change, and the measured result before and after (scores, the judge used):
All scores measured with `fast_judge.py` and confirmed byte-identical in the app via `suggest` under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`:
1. Saved `best.c` under `ido-5.3`: **212** (frame `0xF0` vs `0xC8`, extra `trunc.w.s` before `mfc1 $a2`, 20 downstream float register shifts, and `lw $a0` vs `lw $v0` at `copy_matrix`).
2. Retype `func_803036F8` 3rd param from `M2C_UNK32` to `f32` AND stage the indexed float array read into a fresh `f32 f` local (`f = *(f32 *)((s8 *)&sp60 + D_80348B9F * 4); func_803036F8(..., f);`), plus remove redundant `temp_v0_2..temp_v0_8` locals and `__repair_call_arg*` scaffolding: **212 -> 30** (all 20 float register mismatches and `trunc.w.s` eliminated; automated in `decomp-repair` as `float_indexed_arg_stage`, PR RetroReversing/decomp-repair#3651, which alone drops `best.c` from **212 -> 174**).
3. Declare `func_80309B08` as `void` (instead of `M2C_UNK`) and use `(0, *(u8 **)arg0) + 0x4DD4` for `copy_matrix`: fixes `lw $v1/$a0` -> `lw $v0` (**30 -> 1** with `Blk sp60` at `0x6C($sp)`).
4. Place 3 existing 4-byte scalar locals (`f`, `var_fs0`, `var_s1`) between `sp88[16]` and `Blk sp60`: shifts `sp60` from `0x6C($sp)` to `0x60($sp)` at the exact `0xC8` frame (**1 -> 0**, byte-identical).

Failed experiments that would otherwise be repeated:
- Retyping `func_803036F8` parameter 3 to `f32` WITHOUT staging the indexed array element in an `f32` local caused IDO 5.3 to fold `lwc1 + mfc1` into `lw $a2, ($t4)`, regressing the score to **634** and leaving all downstream float registers shifted.
- Adding a separate `s32 pad[2]` / `pad[3]` array while keeping 5 scalar locals below `sp60` pushed the frame to `0xD0` (score **20**); moving 3 existing scalars between `sp88` and `sp60` kept the exact `0xC8` frame with no padding array.
- Rewriting the `var_s0`/`var_s1` pointer loop as `for (i = 0; i < 6; i++)` regressed to **140**.

What is controlled evidence and what is one function:
- Controlled: `float_indexed_arg_stage` (prototype `f32` + local `f32` staging emitted as one combined child) reproduces `212 -> 174` on `best.c` under `ido-5.3`, and the same `lwc1 $fv0; mfc1 $a2, $fv0` call pattern appears across 25 callers of `func_803036F8` in `aero-fighters-assaul` (including matched callers `func_80297B90` and `func_802A0B50`).
- One function: the `(0, *(u8 **)arg0) + 0x4DD4` comma-temp workaround for `lw $v0` at `copy_matrix` and the exact 3-scalar placement between `sp88` and `sp60` are specific to `func_802FA5F0`.
