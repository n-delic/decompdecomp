---
title: IDO -O2 4x-unrolled early-return search loops must be re-rolled into a single for loop
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-14
---

## Symptom and compiler

Under `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (`aero-fighters-assaul/func_803138B4`, 39 instructions), IDO `-O2` unrolls a small fixed-count early-return search loop by 4x: for 50 `s16` elements (`50 % 4 = 2`), it emits 2 prologue checks (`lh 0x402($a0)`, `or $v0, $a0, $zero`, `lh 0x404($v0)` interleaved with `$v0 = 0x64`, `$v1 = 4`, `$a2 = $a0 + 4`) followed by a 12-iteration loop checking 4 consecutive halfwords (`0x402..0x408($a2)`) per iteration and stepping `$v1` and `$a2` by 8 until `$v1 == 0x64`.

`m2c` decompiles the unrolled assembly literally into two prologue `if` checks plus a `goto loop_4;` block with four `M2C_FIELD(var_a2, s16 *, ...)` checks. Re-compiling the unrolled C under IDO `-O2` cannot recover IDO's own unrolled register allocation (`$v0` = `0x64` limit, `$v1` = counter, `$a2` = cursor) and stalls at score 60.

## Source change and measured result

Re-rolling the unrolled `goto` loop back into a single indexed `for` loop (`for (i = 0; i < 50; i++) { if (arg1 == ((s16 *)((u8 *)arg0 + 0x402))[i]) { return 1; } } return 0;`) lets IDO `-O2` unroll it by 4x identically:

- `func_803138B4` (`aero-fighters-assaul`): **60 → 0** (byte-identical, verified via both `fast_judge.py` and MCP `compile_and_diff`).
- Implemented as Rust-only repair family `ido_unrolled_search_loop` in `RetroReversing/decomp-repair#3335`; running `decomprepair propose best.c --function func_803138B4 --only ido_unrolled_search_loop` emits 1 child in 3.4 ms that judges **0 (byte-identical)**.

## Failed experiments not worth repeating

Over 56 earlier attempts tried tuning the unrolled `goto loop_4` form (swapping local declaration order: 175; explicit `s32 lim = 0x64`: 9830–9975; `do-while` with 4 checks: 6650–9890; `try_local_repairs` on declaration order/signedness/entry init: no improvement over 60). None can recover IDO's internal unroller register assignment from already-unrolled C.

## Scope of evidence

One function (`aero-fighters-assaul/func_803138B4`) measured end-to-end with `fast_judge.py` and the live app judge, plus controlled unit tests in `ido_unrolled_search_loop` covering both `M2C_FIELD` (with `arg0_in` alias scaffolding and `== limit` exit) and raw pointer-offset dereference (`!= limit` exit) forms.
