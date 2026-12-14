---
title: IDO 7.1 bit-cast integer parameter flips add.s operands; unchaining and sorting raw-offset zero stores closes matrix builders
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
families: chained_const_field_store_sort, bitcast_float_param_retype
---

## Case

A 52-instruction N64 orthographic matrix builder (`func_8022A848` in `aero-fighters-assaul`) compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
Because the first parameter is a pointer (`void *arg0` in `$a0`), MIPS O32 passes all subsequent float parameters in integer registers (`$a1`, `$a2`, `$a3`) and on the stack (`0x28($sp)`). The saved best (score 35, 4 differing rows) had two artifacts from earlier searches:

1. The ten `0.0f` matrix field stores were written as out-of-order chained assignments (`*((f32 *)(((char *)arg0) + 8)) = *((f32 *)(((char *)arg0) + 0xC)) = *((f32 *)(((char *)arg0) + 0x18)) = 0.0f; ...`), causing 3 operand-offset mismatches (`0x10`/`0x18`/`0x2C`).
2. `arg1` was declared `s32 arg1` and read via `*(f32 *) &arg1`, causing IDO 7.1 to emit `add.s $f8, $f6, $f14` instead of the target's `add.s $f8, $f14, $f6` (1 register-order mismatch, score 5).

## Source change and measured results

Judged with the app's exact judge (`fast_judge.py` and `compile_and_diff` on `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`):

- Saved best: **35** (3 operand, 1 regalloc)
- Unchain and sort the contiguous `0.0f` raw-offset stores in ascending offset order (`chained_const_field_store_sort`): **35 -> 5** (1 regalloc: `add.s $f8, $f14, $f6` vs `add.s $f8, $f6, $f14`)
- Retype `s32 arg1` + `*(f32 *) &arg1` to `f32 arg1` + `arg1` (`bitcast_float_param_retype`): **5 -> 0** (byte-identical match; stripping `arg0_in`/`arg2_in` copies also matches at **0**)

## Failed experiments

- Swapping the C operand order `-(arg2 + *(f32 *) &arg1)` <-> `-(*(f32 *) &arg1 + arg2)` while keeping `s32 arg1` still scored **5** (`add.s $f8, $f6, $f14` in both orders; hypothesis: IDO uopt/ugen orders commutative `add.s` operands by expression tree weight, placing the memory deref `*(f32 *) &arg1` ahead of the register `arg2`).
- Staging `a1 = *(f32 *) &arg1;` into a local scored **410** (both operand orders).
- Rewriting `-(arg2 + *(f32 *) &arg1)` as `-arg2 - *(f32 *) &arg1` scored **405**.
- Keeping `f32 arg1` with swapped `-(arg1 + arg2)` scored **5** (`-(arg2 + arg1)` is required for **0**).

## Scope and automation

Single-function verified evidence on IDO 7.1 `-O2`, automated as two Rust-only `decomp-repair` families in `RetroReversing/decomp-repair#3264`:
- `chained_const_field_store_sort`
- `bitcast_float_param_retype`
