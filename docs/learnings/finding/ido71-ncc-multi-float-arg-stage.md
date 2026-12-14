---
title: IDO 7.1 NCC large-offset splitting plus multi-float call-argument and u8 guard local staging
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
---

### What the function looked like

`func_802B27D4` in `aero-fighters-assaul` (41 instructions, N64). Under the project default `ido-7.1 -O2 -mips2`, plain large-offset struct/pointer accesses (`0xEDB6` `u8`, `0xEDB8` `f32`) grew the frame to `0x38` instead of `0x28` and lowered the offsets differently (`score 1956`). The saved best (`score 55`) worked around `ido-7.1` with `p = arg0 + 0x7FFF; do { u8 temp = p[0x6DB7]; ... } while (0);` and `p = var_s0 + 0x8000;` scaffolding, leaving 11 float register differences (`$f16/$f18/$f6/$f10/$f4` instead of `$f10/$f16/$f18/$f2/$f12` in the call block and `$f8/$f10/$f18` instead of `$f6/$f4/$f8` in the tail).

### The source change and measured result

All scores measured with `fast_judge.py` and confirmed byte-identical (`score 0`) via `compiler_experiments` + `suggest`:

1. **Switch compiler to `ido-7.1-ncc` (same flags) with plain large-offset or struct-field accesses and float literal `275.0f` for `D_8034121C`** (`1956 -> 75`):
   - `ido-7.1-ncc` (`edgcpfe`) emits the exact `0x28` frame and exact `addiu 0x7FFF; lbu 0x6DB7` / `lui 1; addu; lwc1 -0x1248` / `ori 0x8000; addu; lwc1 0x6DB8` large-offset lowering with zero scaffolding.
   - Leaves 15 register-only diffs (11 float + 4 integer).
2. **Stage both float arithmetic call arguments into distinct `f32` locals before `func_802AFEF0`** (`75 -> 15`):
   - `f32 a = 1000.0f - (*(f32 *)(arg0 + 0xEDB8) * 20.0f); f32 b = 275.0f - (*(f32 *)(arg0 + 0xEDB8) * 10.0f);`
   - Staging only `a` gave `75 -> 45`; staging only `b` regressed `75 -> 785`; staging both together eliminated all 11 float register differences (`$f2`/`$f12` for the two `sub.s` results and `$f6/$f4/$f8` in the tail).
3. **Stage the `if` guard's `u8` load into a local before the `if`** (`15 -> 0`):
   - `u8 flag = *(u8 *)(arg0 + 0xEDB6); if (flag == 1)` (or `switch (*(u8 *)(arg0 + 0xEDB6))` / `s32 flag = arg0->flag;`) moves the guard address/load from `$t6` to `$v0`, closing the final 3 register rows.

Implemented as the Rust-only `decomp-repair` family `float_call_args_multi_stage` (`RetroReversing/decomp-repair#3318`), which handles calls with 2–4 float arithmetic arguments (skipped by `float_value_stage`) and emits both the multi-argument stage (`75 -> 15`) and the combined guard-load stage (`75 -> 0`).

### Failed experiments

- Keeping `ido-7.1` or `ido-5.3` with the `0x7FFF`/`do-while` scaffolding (`best.c`) and staging `a, b`: stuck at `55` (and `770` with `extern f32 D_8034121C`).
- `ido-7.1-ncc` with `-O1` (`2702`), `-O3` (`704`), `-O2 -g3` (`320`), `-O2 -mips1` (`1230`): confirmed `-O2 -mips2`.
- Staging only the second float call argument `b` under `ido-7.1-ncc`: regressed `75 -> 785`.

### Scope of evidence

One function (`func_802B27D4` in `aero-fighters-assaul`) with controlled single-edit and combined measurements on both raw-offset and struct-field forms (`75 -> 15 -> 0`). Hypothesis on IDO 7.1 NCC `edgcpfe`/`uopt`: `edgcpfe` lowers large struct/pointer offsets (`>= 0x8000`) differently from `cfe` (matching the target's `0x28` frame without manual base splits), and staging multiple inline float call arguments into distinct `f32` locals lets `uopt` color them into `$f2`/`$f12` rather than rotating temporary registers.
