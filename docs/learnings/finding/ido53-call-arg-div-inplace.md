---
title: IDO 5.3 -O2 in-place parameter division before call keeps parameter in $s0 and separates sra $t0 from $a0/$a1 setup
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:
- 62-instruction N64 EEPROM read wrapper (`aero-fighters-assaul` `func_80230C78`, `uvFileRead`, and its twin `func_80230B80`, `uvFileWrite`) compiled with `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (project default was `ido-7.1`).
- After four guard `if` checks that print an error and return 0, the function calls `osEepromLongRead(&gSiMesgQueue, offs / 8, buf, nbytes)`.
- Target keeps `offs` (`arg1`) in `$s0`, computes `bgez $s0; sra $t0, $s0, 3; addiu $at, $s0, 7; sra $t0, $at, 3; andi $a1, $t0, 0xFF`, and schedules `addiu $a0, $a0, %lo(gSiMesgQueue)` after `andi`.

The source change, and the measured result before and after (scores, the judge used):
- Hoisting the division out of the call argument into an in-place update on the parameter before the `if` statement (`arg1 /= 8; if (func_8023E1F0(gSiMesgQueue, arg1, arg0, arg2) != 0)`) with a `u8` parameter prototype for `func_8023E1F0`:
  - Clean m2c draft under `ido-5.3 -O2`: **2346 -> 0** (exact byte-identical match, verified via `fast_judge.py` and applied via `compiler_experiments` + `suggest`).
  - Hypothesis (not confirmed in IDO source): mutating `arg1 /= 8;` before the call raises `arg1`'s register-allocation priority enough for `uopt` to keep it in `$s0` instead of spilling to `0x24($sp)`, and separates the signed-division `bgez`/`sra $t0` from `$a0`/`$a1` call setup.
  - Automated in Rust-only `decomp-repair` family `call_arg_div_inplace` (PR RetroReversing/decomp-repair#3342).

Failed experiments that would otherwise be repeated:
- Under `ido-7.1 -O2`, `arg1 /= 8;` emits `bgez $s0; move $at, $s0; addiu $at, $s0, 7; sra $s0, $at, 3` (score 220); `ido-7.1` does not place `sra` in the `bgez` delay slot for this shape.
- Keeping `!= (arg1 * 0)` from the saved best (score 75 under `ido-7.1`, 175 under `ido-5.3`) kept `arg1` in `$s0` artificially, but left `sra $a1` and hoisted `addiu $a0, %lo(gSiMesgQueue)` ahead of `bgez`.
- Plain `arg1 / 8` inline in the call (without `arg1 /= 8;`) spilled `arg1` to `0x24($sp)` across `ido-5.3` and `ido-7.1` at `-O1`, `-O2`, `-O3`, `-mips1`, `-mips2`, `-g3` (scores 1572–2807).
- `register s32 arg1` had no effect on `arg1` spilling under `ido-5.3` or `ido-7.1`.

What is controlled evidence and what is one function:
- Verified on `aero-fighters-assaul` `func_80230C78` (2346 -> 0 from clean m2c draft via `call_arg_div_inplace` under `ido-5.3 -O2`; saved best 75 -> 0). Same target structure appears in twin `func_80230B80`.
