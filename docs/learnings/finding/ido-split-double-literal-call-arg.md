---
title: IDO 7.1 single lui $at for varargs double literal vs two lui for extern f64 or split ints
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-14
---

## Symptom

Under IDO 7.1 (`-O2 -mips2 -G 0`), passing a `.rodata` `double` literal in MIPS O32 `$a2/$a3` (such as a varargs call `func_8021CEF8(6, 3, 0.995, 0)`) emits a single `lui $at` followed by two `lw` loads:

```asm
lui $at, %hi(D_803435B8)
lw  $a2, %lo(D_803435B8)($at)
lw  $a3, %lo(D_803435BC)($at)
```

`m2c` decompiles this as two consecutive 32-bit `extern int` / `s32` globals (`D_803435B8` and `D_803435BC`, often via single-use `*_stage` locals), so `double_literal_global` never fires (the symbol is not declared `f64`/`double`) and IDO emits two separate `lui` instructions (`lui $a2` and `lui $a3`).

## Source change and measured result

On `aero-fighters-assaul` `func_802D8898` (88 instructions, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`):

- Saved best (two `extern int` globals `D_803435B8`/`D_803435BC` via stage locals): **score 115** (app judge / `fast_judge.py`).
- Replacing the pair with the 8-byte `.rodata` double literal `0.995` (`0x3FEFD70A3D70A3D7`), removing the dead stage locals and externs, and updating `func_8021CEF8` to `s32 func_8021CEF8(s32, ...);` (or `s32 func_8021CEF8(s32, s32, f64, s32);`): **score 0 (byte-identical)** in both `fast_judge.py` and MCP `compile_and_diff`.

Automated as Rust-only `decomp-repair` family `split_double_literal_call_arg` (PR `RetroReversing/decomp-repair#3358`).

## Failed experiments

- Declaring `extern f64 D_803435B8;` and calling `func_8021CEF8(6, 3, D_803435B8, 0)` with `s32 func_8021CEF8(s32, s32, f64, s32);`: **score 125** (`fast_judge.py`). IDO 7.1 still emits two separate `lui`s (`lui $a2, %hi(D_803435B8)` and `lui $a3, %hi(D_803435BC)`) for an `extern f64`, and only emits the single `lui $at` when the value is a `double` literal in `.rodata`.
- Earlier attempts using `extern int D_803435B8[2]` or `int *p = &D_803435B8`: **score 405** (IDO adds an `addiu` base calculation).

## Scope

Controlled comparison on one function (`func_802D8898`): toggling only `extern f64 D_803435B8` (125) vs `0.995` (0) isolates the `.rodata` double-literal requirement in IDO 7.1.
