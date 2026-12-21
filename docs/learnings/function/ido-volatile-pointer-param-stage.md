---
title: IDO 7.1 volatile pointer parameter home and vtable dispatch staging
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

## Function and compiler
- Project: `aero-fighters-assaul` (N64), `func_80303EEC` (renamed `setupVehicleFormation`, 109 instructions, C++ virtual method slot 8 of `D_80345B80`).
- Compiler/flags: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Target prologue saves `$s0`, `$ra`, `$fs0` (`0x38..0x44($sp)`), stores `$a1`/`$a2`/`$a3` into their parameter homes (`0x5C..0x64($sp)`), and reloads `arg3` from `0x64($sp)` three times: once for the 3-use vtable dispatch (`lw $a2, 0x64($sp)`), once for `setObjectPosition`, and once for `setObjectAngle`. Frame size is `0x58` with `sp4C` (`arg0 + 0x70`) at `0x4C($sp)`.

## Source change and measured scores (`fast_judge.py` and app `compile_and_diff`)
- Saved best (`best.c`, score **520**): carried a bogus 4th parameter `f32 unused_parameter` (pushing `arg3` to the 5th stack slot `0x68($sp)` and reusing `$s0` for it), plus `arg0_in = 0;` relay and `do { ... } while (0);` scaffolding.
- Clean 4-arg form (`cand1.c`, score **1185**): dropping the unused parameter and scaffolding put `arg3` in `$a3`, which IDO allocated to `$s1` (shrinking frame to `0x50` and replacing all `lw ..., 0x64($sp)` reloads with `move ..., $s1`).
- Qualifying `arg3` as `u8 * volatile arg3` (score **446**): kept `arg3` in `0x64($sp)` with no `$s1` save, but reloaded `arg3` three times inside the vtable dispatch and left the frame at `0x50`.
- Declaring a function-scoped `u8 *tmp;` and staging `tmp = arg3;` immediately before the 2-statement vtable dispatch (`sp4C = *(void **)(tmp + 0x1A0); ((void (*)(...))...)(..., tmp);`): **446 -> 0** (exact byte-identical match verified by both `fast_judge.py` and the app's `compile_and_diff`). The function-scoped non-volatile local both collapses the three volatile reloads in the dispatch into one `lw $a2, 0x64($sp)` and reserves the 4-byte local slot that aligns the frame to `0x58` with `sp4C` at `0x4C($sp)`.
- Rust-only `decomp-repair` family `volatile_pointer_param_stage` (`RetroReversing/decomp-repair#3802`) reproduces both `best.c` (520 -> 0) and `cand1.c` (1185 -> 0) on child 0.

## Failed experiments
- `volatile u8 *arg3` (pointer-to-volatile instead of volatile pointer `u8 * volatile arg3`) on `best.c`: 720 (pointer itself still stays in a register).
- Block-scoped `{ u8 *tmp = arg3; ... }` with `s32 pad;` (before or after `void *sp4C;`): 3 (placed `sp4C` at `0x48($sp)` instead of `0x4C($sp)`).
- `*&arg3` without `volatile`: 1179 (IDO still allocates `$s1`).

## Scope of evidence
- Single-function observation on `func_80303EEC` / `setupVehicleFormation` under IDO 7.1 `-O2 -mips2`.
