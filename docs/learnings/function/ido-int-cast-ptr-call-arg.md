---
title: IDO -O2 integer cast on local array call argument shifts frame and spills register
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-21
---

## Symptom
On Aero Fighters Assault (`func_802C3978`, 140 instructions, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), the saved best (score 315) had a local matrix `f32 sp5C[16]` passed to `func_802AAE40` through an integer cast `(s32)sp5C` because m2c's prototype (and even `func_802AAE40`'s own autopilot-matched C) declared the second parameter as `s32`. Under IDO 7.1 `-O2`, casting a local array's address to `s32` in a call argument caused uopt/ugen to spill `$s1` and shift `sp5C` from `0x5C($sp)` to `0x60($sp)`.

## Source change and measured results (`fast_judge.py` / app judge)
1. Retype `func_802AAE40`'s second parameter from `s32` to `void *` and drop the `(s32)` cast at both call sites (`(s32)sp5C` -> `sp5C`):
   - Alone on `saved_best`: **315 -> 15** (eliminates all register/spill diffs, leaving only 15 stack-offset rows from the missing 4-byte `s32 n;` slot above `sp5C`).
   - Same single edit on sibling `func_802C3744`: **318 -> 18**.
2. Aligning the frame locals with matched neighbour `func_802C3BA8` (`s32 spB0[2]`, `s32 n` for `func_802AD4E8`, hoisting `f32 saveX; f32 sp4C[2];` after `void *sp58`, `f32 arg1`, and reusing `sp58` directly): **15 -> 0** (byte-identical).

## Failed experiments
- Hoisting `sp4C`/`saveX`, adding `s32 n`, widening `spB0[2]`, folding `temp_v0` into `sp58`, and changing `arg1` to `f32` *without* dropping `(s32)sp5C`: **315 -> 300** (every local/frame edit was masked by the `(s32)sp5C` spill).
- Using `f32 sp4C[3]` instead of `f32 saveX; f32 sp4C[2];`: **383** (forces `sp5C[3][0]` to spill to `0x54($sp)` instead of staying in `$f20`).

## Automation
Implemented as Rust-only `decomp-repair` family `callee_int_cast_ptr_arg` (RetroReversing/decomp-repair#3742), which is purely source-driven (`needs: &["source", "name"]`) so it works even when the callee itself was matched with an `s32` parameter.
