---
title: void call float arg capture
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-18
---

## Symptom

In `func_8029DBB0` (`aero-fighters-assaul`, 94 instructions, IDO 7.1 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`), the saved m2c draft scored 200 with only one instruction mismatch:

- Target: `jal func_8031823C; lw $a0, 0x80($sp); mfc1 $a1, $f0; addiu $a0, $sp, 0x40; jal func_802D0154; addiu $a2, $zero, 0x7a`
- Candidate: `jal func_8031823C; lw $a0, 0x80($sp); addiu $a0, $sp, 0x40; move $a1, $zero; jal func_802D0154; addiu $a2, $zero, 0x7a`

Because `func_8031823C` is a C++ vtable thunk that was matched as `void func_8031823C(void *)` (calling a virtual method right before returning compiles to identical bytes regardless of return type), m2c did not know it returns `f32` in `$f0` and instead emitted `func_802D0154(&sp40, 0.0f, 0x7A);` with `M2C_UNK` as the second parameter.

## Source change and measured result

1. Retyped `void func_8031823C(void *);` to `f32 func_8031823C(void *);`.
2. Retyped `M2C_UNK func_802D0154(f32 *, M2C_UNK, M2C_UNK);` to `M2C_UNK func_802D0154(f32 *, f32, M2C_UNK);`.
3. Captured the return value into an existing `f32` local (`temp_fv0 = func_8031823C(sp80); func_802D0154(&sp40, temp_fv0, 0x7A);`).

Measured with `fast_judge.py` and verified via `setup.py try` (`compile_and_diff`):
- Starting `best.c`: 200
- Nested call `func_802D0154(&sp40, func_8031823C(sp80), 0x7A);`: 28 (exact instructions, but IDO grew the stack frame by 8 bytes from `-0x88` to `-0x90` for an expression temp)
- Capturing into existing `f32` local `temp_fv0`: **0 (byte-identical)**

## Failed experiments

- Passing `0.0f` with an `f32` prototype or through `f32 zero = 0.0f;` (prior agents, 1000–1175): IDO folds float `0.0f` in an integer register slot to `move $a1, $zero` or allocates a separate FP register rather than reading `$f0`.
- Passing `*(M2C_UNK *)&unset_f0`: loads from stack (`lw $a1, 0x84($sp)`), still 200.

## Automation

Added Rust-only `decomp-repair` family `void_call_float_arg_capture` (`RetroReversing/decomp-repair#3625`). Running `decomprepair propose best.c --function func_8029DBB0 --only void_call_float_arg_capture` emits 5 variants; the first 3 (capturing into existing `f32` locals) score **0 (byte-identical)** directly from the starting `best.c`.

## Scope of evidence

Observed and verified on one function (`func_8029DBB0` in `aero-fighters-assaul`); general MIPS O32 / IDO pattern whenever a matched `void` thunk actually returns `f32` in `$f0` and the immediately following call takes that float in an argument register.
