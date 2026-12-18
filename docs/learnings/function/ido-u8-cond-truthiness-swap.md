---
title: ido u8 cond truthiness swap
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-18
---

## Case
- Project: `aero-fighters-assaul`, function `func_803207A4` (80 instructions).
- Compiler: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Saved best (score 285) matched 75/80 instructions and the exact `0x48` frame, differing only in testing `(sp47 != 0xFF) && (arg1 != 0)` where the target tested `arg1` first (`lbu $t8, 0x4f($sp); ...; beqz $t8`) and then `sp47 != 0xFF` (`beql $v0, $at`), followed later by `if (arg1 == 0)` (`lbu $t0, 0x4f($sp); bnel $t0, $zero`).

## Source change & measured result
- Swapping the `&&` operands alone (`if ((arg1 != 0) && (sp47 != 0xFF))`) regressed 285 -> 517 (frame grew `0x48` -> `0x50`): under IDO 7.1 `-O2`, testing `u8 arg1` with explicit `!= 0` and then `== 0` causes `uopt` to CSE the promoted `u8 -> s32` load across the intermediate calls and spill it (`sw $t8, 0x34($sp)`).
- Combining the swap with bare truthiness (`if (arg1 && (sp47 != 0xFF))` with `if (arg1 == 0)` below) or using `if (!arg1)` below avoids the CSE spill, reloads `lbu $t0, 0x4f($sp)` directly from the parameter's home slot, keeps the `0x48` frame, and matches byte-identically:
  - `fast_judge` & app `compile_and_diff`: **285 -> 0** (exact match).
- Generalized as Rust-only `decomp-repair` family `ido_u8_cond_truthiness_swap` (RetroReversing/decomp-repair#3649), verified via `decomprepair propose --only ido_u8_cond_truthiness_swap` on the saved best (`child 0`: 285 -> 0).

## Failed experiments
- `if ((arg1 != 0) && (sp47 != 0xFF))` with `if (arg1 == 0)`: 517 (CSE spills `$t8` to `0x34($sp)`, frame `0x50`).
- Nested `if (arg1 != 0) { if (sp47 != 0xFF) { ... } }`: 517 (same CSE spill), 502 without `s32 pad`.
- `if (arg1 != 0) { ... } else { ... }`: 1090 (different control-flow merge).
- `if ((arg1 & 0xFF) == 0)`: 622; `if ((s32)arg1 == 0)`: 517; local copy `u8 a1 = arg1;`: 517.
- `volatile u8 arg1` with `(arg1 != 0)`: also 0, but unnecessary scaffolding once bare truthiness `arg1 && ...` is used.

## Scope of evidence
- One function (`func_803207A4`), confirming the same IDO 7.1 `-O2` `u8` parameter CSE-spill mechanism previously observed on standalone `if (arg1 != 0)` in `func_802ABF54` (`ido_u8_truth_unnest_stepped_arg`), extended here to compound `&&` conditions and `if (!arg1)`.
