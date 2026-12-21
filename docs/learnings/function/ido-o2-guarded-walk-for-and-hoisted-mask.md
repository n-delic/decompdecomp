---
title: IDO -O2 guarded pointer-walk loops to counted indexed for loops with hoisted mask
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-21
---

## Symptom
On Aero Fighters Assault (`func_803120FC`, 49 instructions, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), the saved best (score 425 after 63 attempts) kept m2c's guarded `for (;;)` pointer-walk loops with a bound local `n = *(s32 *)((u8 *)arg0 + 0x300); i = 0; if (n > 0) { mask = arg1 & 0xFFFFFF; p = arg0; for (;;) { i = i + 1; ... } }`. Under IDO 7.1 `-O2`, keeping `n` in a local and manually walking `p` swapped `n`/`mask` between `$v0` and `$a3` and reordered the second loop's preheader (`blez` vs `lui`/`ori`).

## Source change and measured results (`fast_judge.py` / app judge)
1. Saved best (`best.c`): **425**
2. Hoisting `mask = arg1 & 0xFFFFFF;` to function entry alone (keeping guarded `for (;;)` loops and `n` local): **560** (worse alone).
3. Converting both guarded `for (;;)` pointer-walk loops to counted indexed `for (i = 0; i < *(s32 *)((u8 *)arg0 + 0x300); i++)` loops reading `((s32 *)((u8 *)arg0 + 0x290))[i]` (inlining `n`, keeping `mask` inside the loops): **70**.
4. Combining counted indexed `for` loops with hoisting `mask = arg1 & 0xFFFFFF;` to function entry (and using `mask` in the middle `if`): **0** (byte-identical; same 0 both with plain casts and with a typed struct + `u8` return).

## Failed experiments
- Keeping `n = *(s32 *)((u8 *)arg0 + 0x300);` as a local variable with counted `for (i = 0; i < n; i++)` and hoisted `mask`: **640** (IDO still assigns `n` before `mask`).
- Inlining `n` into `best.c` with hoisted `mask` while keeping `for (;;)` pointer walks: **240**.
- Using `for (i = 0; i < count && !found; i++)` or `while (i < count && !found)`: **3300**.

## Automation
Implemented as Rust-only `decomp-repair` family `guarded_walk_for_hoist` (RetroReversing/decomp-repair#3776). On `func_803120FC`'s saved best (425), `decomprepair run guarded_walk_for_hoist` emits child 0 scoring **0** (combined counted `for` + hoisted invariant) and child 1 scoring **70** (counted `for` only).
