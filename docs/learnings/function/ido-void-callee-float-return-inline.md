---
title: IDO void-prototyped callee wrapper returning f32 read via uninitialized local
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-18
---

## Function and compiler
- Project: `aero-fighters-assaul`, `func_802E2868` (304 instructions), compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Saved best (score 215) called `func_80318194(arg0->mD8);` as a `void` function in two `if`/`else` branches and immediately read an uninitialized `f32 sp24;` (`sp24` was only assigned later at `sp24 = arg0->m8C;`) in `arg0->m98 = (f32)(sp24 + ...);` (the second branch also wrapped in `do { ... } while (0);`).
- Target assembly used `$fv0` (`$f0`) directly after each `jal func_80318194`, with no `lwc1 $f0, 0x38($sp)` reload. Inspection of matched `func_80318194` showed it ended by calling `f32 func_802D2574(var_a1);` without an explicit `return`, so it had been matched as `void` while still returning `$f0` in MIPS ABI.

## Source change and measured result
- Retyped `void func_80318194(void *);` to `f32 func_80318194(void *);`, unwrapped the `do { ... } while (0);`, and substituted `func_80318194(arg0->mD8)` in place of `sp24` in both branches.
- Measured with `fast_judge.py` and confirmed with `compile_and_diff` (`setup.py try`): **215 -> 0** (byte-identical, rev `cce1614e914d8de63fb8`).
- Implemented as Rust-only `decomp-repair` family `void_call_float_return_inline` (PR RetroReversing/decomp-repair#3634); `decomprepair propose` on the saved best emits 1 proposal in 2.3 ms that judges **215 -> 0**.

## Failed experiments
- Removing the existing dead local store `__repair_sp24_1 = var_fv1;` dropped the IDO `-O2` stack frame from `0x48` to `0x40` (score 23, 23 stack-offset rows only, all instructions/registers identical); keeping it preserved the `0x48` frame for score 0.
- Earlier agents tried swapping `add.s` operands (unchanged at 215) and hoisting `sp24 = arg0->m8C;` to function entry (1130, worse).

## Scope
- Single-function observation on `func_802E2868`, generalized into `void_call_float_return_inline` for any `void`-prototyped callee called 1+ times immediately before statements reading an uninitialized `f32`/`f64` local (covering both `unset_f0` and later-assigned locals like `sp24`).
