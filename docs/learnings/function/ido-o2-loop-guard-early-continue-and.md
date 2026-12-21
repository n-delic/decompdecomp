---
title: IDO -O2 three-loop table search: missing callee argument, parameter_second_copy, and De Morgan loop_guard_early_continue
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

## Function and compiler
- `aero-fighters-assaul` `func_802A9238` (93 instructions), compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Saved best (score 380) had a wrong prototype and missing argument on `func_80317D90(void)` (matched callee is `u8 func_80317D90(void *)`), plus three m2c `goto` loops that stalled eight prior sessions at 380.

## Source change and measured result (exact judge)
1. Fixed `u8 func_80317D90(void *)` and `s32 func_803183A0(void *)`, rewrote the three `goto` loops as clean `for` loops over struct array fields (`arr1`/`count1` at `0x6EEC`/`0x6EFC`, `arr2`/`count2` at `0x6F94`/`0x6FB8`, `arr3[40]` at `0x7050`), with `if (found != NULL) return found; return found;`:
   - `380 -> 145` (93/93 instructions identical, 29 regalloc rows: `$s3`/`$s4` swapped for `arg0`/`arg1`, and `$s1`/`$s2` swapped for loop 1–2 counter `i` vs loop 3 strength-reduced `i * 4` / `0xA0`).
2. Existing `decomp-repair` family `parameter_second_copy` (`Arg0Struct *arg0_2 = arg0;` used once in loop 1's `arg0_2->arr1[i]`):
   - `145 -> 60` (resolves `$s3`/`$s4`, leaving only 12 regalloc rows: `$s1`/`$s2` swapped).
3. Flattening loop 3's `if (arg0->arr3[i] != NULL && func_803183A0(arg0->arr3[i]) == arg1) { found = arg0->arr3[i]; break; }` via De Morgan to `if (arg0->arr3[i] == NULL || func_803183A0(arg0->arr3[i]) != arg1) { continue; } found = arg0->arr3[i]; break;`:
   - `60 -> 0` (byte-identical match, rev `2e6a71f3a75e08308af5`).
4. Extended Rust-only `decomp-repair` family `loop_guard_early_continue` (`RetroReversing/decomp-repair#3754`) to handle top-level `&&` conjunctions of comparisons (including calls) via De Morgan (`A && B` -> `!A || !B`), preserving left-to-right short-circuit order. On the 60-score seed it emits the exact 0-score source directly.

## Failed experiments
- Reordering declarations, `while` loops, `do`/`while` loops, `i <= 39`, `++i`, `register s32 i`, `s32 key = arg1`, and `i2 = i` copies all compiled to identical instructions under IDO 7.1 `-O2` (score 145 or 60).
- Splitting loop counters (`s32 i, j, k;` or `s32 i, j;`) regressed to 175–400.
- `void **arr1 = arg0->arr1` / `arr3 = arg0->arr3` regressed to 530–985.
- `ido-5.3 -O2` gave the exact same score (145) on the clean 3-loop form; `-g3` regressed to 590.

## Scope
- Single-function observation on `aero-fighters-assaul` `func_802A9238`. Hypothesis (unconfirmed in proprietary IDO source): inverting a loop's trailing `&&` guard into an early `||` `continue` alters the CFG block structure seen by uopt's live-range priority calculation, flipping the `$s1`/`$s2` assignment between the loop 1–2 counter and loop 3's strength-reduced induction variable without changing emitted instructions.
