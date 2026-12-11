---
title: passthrough zero arg ido cse
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-11
---

## Function & Compiler
- N64 IDO 7.1 (`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), 43-instruction function (`func_8022FE90` in `aero-fighters-assaul`).
- Target prologue: `addiu $sp, $sp, -0x18; sw $ra, 0x14($sp); jal func_8022FB4C; sw $a1, 0x1c($sp)` — `$a0` is passed straight through to `func_8022FB4C` without being homed, while `$a1` is saved across the call and reloaded (`lw $a1, 0x1c($sp)`).
- Saved best (score 7) had a 1-parameter signature `void func_8022FE90(s32 arg1_in)` with a copy-and-zero scaffold (`s32 arg1; arg1 = arg1_in; arg1_in = 0;`), a 0-arg call `func_8022FB4C()` against `u16 *func_8022FB4C(void);`, and a 4-deep `do { temp_a0 = *(s32 **)((u8 *)D_8024E710 + 0x1C); } while (0);` fence.

## Source Change & Measured Result
All scores measured with `fast_judge.py` and confirmed with `compile_and_diff` (`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`):
- Saved best: **7** (`arg1_in` scaffold + 0-arg `func_8022FB4C()` + 4-deep `do-while(0)` fence).
- Adding missing first parameter `u32 arg0`, passing it to `func_8022FB4C(arg0)` (updating prototype to `u16 *func_8022FB4C(u32 arg0)`), and stripping the `arg1_in` scaffold and `do-while(0)` fence while keeping `temp_a0` as a local (`cand1.c`): **90** (prologue and `$a1` spill matched 100%; only a `$a0`/`$v1` register swap between `temp_a0` and `temp_v1`).
- Inlining `temp_a0 = *(s32 **)((u8 *)D_8024E710 + 0x1C)` at both uses (`cand2.c`, clean zero-scaffolding C): **0** (exact match; IDO CSEs the repeated base pointer load into `$a0` while keeping `temp_v1` in `$v1`).
- Keeping the saved best's 4-deep `do-while(0)` fence while only widening `func_8022FE90(s32 arg0, s32 arg1)` + `func_8022FB4C(arg0)` and collapsing `arg1_in` -> `arg1` (`cand3.c` / `passthrough_param_gap` child 0): **0** (exact match in one step).

## Failed Experiments
- Passing an unused first parameter (`(s32 unused, s32 arg1)`, `(void *unused, s32 arg1)`, `(f32 arg0, s32 arg1)`) while leaving `func_8022FB4C()` with 0 arguments: **190–200** (IDO homes the unused `$a0`/`$f12` at `0x18($sp)`).
- Inlining both `temp_a0` and `temp_v1` (`cand4.c`): **90** (same `$a0`/`$v1` swap).
- Swapping declaration order of `temp_a0` and `temp_v1` (`cand5.c`): **90**.
- Adding a second element local `temp_v2 = (s32 *)temp_a0[*temp_v0]` (`cand6.c`): **60**.

## Controlled vs Single-Function Evidence
- Single-function observation on `func_8022FE90`: inlining a CSE-able pointer base local (`temp_a0`) shifts its allocation from `$v1` to `$a0` under IDO 7.1 `-O2`.
- Reusable repair fix (`decomp-repair` `passthrough_param_gap`, PR #2882): `passthrough_param_gap` previously skipped all 0-argument calls and `void` prototypes even when `gap == 0` (`arg0` missing), and did not recognize `argN_in` copy scaffolding. Extending it to widen `callee()` / `callee(void)` for `gap == 0` and fold `argN_in` copy scaffolds reproduces the `7 -> 0` match in one step.
