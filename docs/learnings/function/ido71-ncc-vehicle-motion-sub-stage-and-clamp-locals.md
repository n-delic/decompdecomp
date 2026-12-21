---
title: IDO 7.1 NCC scaled subtraction local staging and clamp-constant local reuse for $f12/$f14/$f16 coloring
kind: function
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
---

## Function and compiler profile

- Project: `aero-fighters-assaul` (N64), function `updateVehicleMotion` (`func_802E0438`, `0x802E0438`, 218 instructions, `gVehicleVtable` slot 2).
- Project default compiler: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (saved best score **758**, missing `mul.s $f16, $f2, $f18` for `* 1.0f`, missing `lwc1`/`mfc1` for `F(0x9C)`, and using `f32 sp34[8]` frame padding).
- Matched compiler: `ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.

## Source changes and measured results

Measured with `fast_judge.py` and confirmed byte-identical (`score = 0`) in the app via `suggest`:

1. **Switch to `ido-7.1-ncc -O2` + clean source (`758 -> 310`):**
   - `edgcpfe` preserves the runtime `mul.s` by `1.0f` (`var_ft4 = (F(0xB4) - F(0xA0)) * 1.0f`), emits the exact `0x58` frame with 10 scalar locals (no `sp34[8]` array), and inlines the CSE `(maxSpeed - minSpeed) * 0.5f` spilled at `0x24($sp)` (dropping `do { do { ... } while (0); } while (0);` scaffolding).
   - Fixed `extern f32 D_80343CD4;` (scalar, not array) and `F(arg0, f32, 0xA0) *= F(arg0, f32, 0x8E8);`.
   - Staged `roll = F(arg0, f32, 0x9C);` before the `if (F(0x18) == 0xE && ...)` chain to emit `lwc1 $f0, 0x9c($s0)` and `mfc1 $a1, $f0`.
2. **Reorder 10 locals (`roll, var_ft4, temp, one, hi, lo, mc, minSpeed, maxSpeed, v1`) to match stack home offsets (`310 -> 275`):**
   - Eliminated all 5 stack-offset and 6 operand diffs (`0x50` `var_ft4`, `0x40` `lo`, `0x38` `minSpeed`, `0x34` `maxSpeed`, `0x24` CSE spill).
3. **Vtable `this`-adjustment integer add + stage first scaled subtraction (`275 -> 205`):**
   - `(void *)(F(v1, s16, off) + (s32)mc)` fixed all 4 `addu $a0, $tX, $v0` operand orders.
   - `temp = F(arg0, f32, 0x5CC) - F(arg0, f32, 0xAC); F(arg0, f32, 0xA0) = temp * D_80343CD4;` moved `sub.s` into `$f0` and cleared the entire `0x5CC - 0xAC` / `0x8E8` block.
4. **Stage second scaled subtraction into a separate `f32` local (`205 -> 50 -> 40`):**
   - `diff = F(arg0, f32, 0xB4) - F(arg0, f32, 0xA0); var_ft4 = diff * temp;` moved `sub.s` into `$f2`, flipped `F(0xA0)` to `$f12` and `var_ft4` to `$f16`, leaving only an 8-row `$f14 <-> $f16` swap between the `(maxSpeed - minSpeed) * 0.5f` CSE temp and `hi`.
   - Shipped as JSON rule `rules/ido_float_sub_mul_stage.json` in `RetroReversing/decomp-repair#3924` (verified `275 -> 75` on the pre-staging seed).
5. **Reuse `lo = 1.0f;` and `hi = -1.0f;` in the earlier clamp constants (`40 -> 0`, byte-identical):**
   - Hypothesis (not confirmed in compiler source): reusing `lo` for `1.0f` and `hi` for `-1.0f` in the earlier clamp comparisons raises both locals' `uopt` coloring priorities above the `(maxSpeed - minSpeed) * 0.5f` CSE temporary, giving `lo -> $f12`, `hi -> $f14`, and the CSE temp `-> $f16`.

## Failed experiments

- `ido-7.1 -O2` and `ido-7.1 -O2 -g3` on `best.c` and clean source (`758`/`763`/`1773`): C `cfe` folds `* 1.0f` away, dropping `mul.s $f16, $f2, $f18`.
- `register f32 hi;`, moving `hi` in declaration order, nested `if`s, `hi = getSubObjectF32(...); hi -= ...;`, and `>` vs `<` on `cand7d.c`: all remained at score **40** (`halfRange` CSE temp stayed in `$f14`, `hi` in `$f16`).
- `static inline void clamp_vel(...)`: scored **2152** (changed evaluation order and frame size).

## Scope of evidence

- Single-function verified match (`updateVehicleMotion` / `func_802E0438` in `aero-fighters-assaul`).
- Reusable repair: `ido_float_sub_mul_stage` / `ido_float_sub_mul_stage_one` merged in `RetroReversing/decomp-repair#3924` (needs pin bump in `pyproject.toml`).
