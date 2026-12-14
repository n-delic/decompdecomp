---
title: IDO 7.1 NCC float-compare f32 local staging, 4x4 matrix sizing, and 8-byte smaller base frame
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-14
families: [ido_float_compare_stage]
---

## Case

A 109-instruction N64 rendering helper (`func_802F87F0` in an N64 flight-combat game) stalled at score 33 under the project default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (5 float regalloc diffs, 8 stack-offset diffs).

The saved best inlined a narrowed double subtraction into the RHS of an `if` comparison (`if (*(f32 *)(...) <= (f32)(func_80207130(0) - *(f32 *)((s8 *)arg0 + 0x20)))`), declared four spilled `u8` locals (`sp53..sp50`) and a pointer temporary (`u8 *temp_v0`) above an undersized matrix buffer `char sp58[0x38]`, and left `sp53..sp50` at `0x93..0x90($sp)` instead of target `0x53..0x50($sp)` below the 0x40-byte matrix at `0x58..0x97($sp)`.

## Source change and measured result

Measured with `fast_judge.py` and verified live with `compiler_experiments` + `suggest`:

1. **Stage the narrowed `(f32)(...)` comparison operand into an `f32` local** (`t = func_80207130(0) - *(f32 *)((s8 *)arg0 + 0x20); if (t >= *(f32 *)(*(s8 **)((s8 *)arg0 + 0x44) + 4))`):
   - Eliminated all 5 float regalloc diffs (`lwc1 $f16 -> $f10`, `cvt.s.d $f10 -> $f2`, `c.le.s`, and downstream `mtc1`/`swc1 $f18 -> $f16` for `224.0f`).
   - Score under `ido-7.1`: **33 -> 11** (11 stack diffs only; frame grew `0x98 -> 0xA0`, `sp58` at `0x60`).
2. **Promote `char sp58[0x38]` -> `f32 sp58[4][4]` at top of declarations, place `f32 t` immediately after it (`0x54..0x57`), sink `u8 sp53..sp50` below `t` (`0x50..0x53`), and inline `u8 *temp_v0`**:
   - Hypothesis (unconfirmed in proprietary IDO source): `ido-7.1` C (`cfe`) reserves `0x18` bytes (`0x40..0x57`) above saved registers here whereas `ido-7.1-ncc` (`edgcpfe`) reserves `0x10` bytes (`0x40..0x4F`), and each top-level scalar local (`temp_v0`, `t`) reserves a 4-byte stack slot.
   - Under `ido-7.1`: score remained **11** (frame `0xA0`, `sp58` at `0x60`, `sp53..sp50` at `0x5B..0x58` — every stack offset +8 bytes).
   - Under `ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`: score **36 -> 0** (byte-identical match; frame `0x98`, `sp58` at `0x58`, `sp53..sp50` at `0x53..0x50`).

The Rust-only `decomp-repair` family `ido_float_compare_stage` (`RetroReversing/decomp-repair` PR #3255) reproduces both steps directly from the saved best: children 0–1 score 11 on `ido-7.1` (8 on `ido-7.1-ncc`), and combined children 2–3 score 11 on `ido-7.1` and **0** on `ido-7.1-ncc`.

## Failed experiments

- `ido-5.3 -O2`: identical to `ido-7.1` on both `best.c` (score 33) and the transformed source (score 11, frame `0xA0`).
- `ido-7.1` with `char sp58[0x34]`, `u8 sp53..sp50`, `f32 t`: score 9 (frame `0x98`, `sp58` at `0x60`, `sp53..sp50` at `0x5F..0x5C`).
- `ido-7.1` with `struct { u8 r, g, b, a; } c` or `u8 c[4]`: score 11 (frame `0xA0`) or 3523 (changed callee-saved register allocation).
- `ido-7.1-ncc` with `f32 t` inside an inner `{ ... }` block (no 4-byte slot between `sp58` and `sp53..sp50`): score 8 (`sp53..sp50` landed at `0x57..0x54` instead of `0x53..0x50`).

## Evidence level

One function (`func_802F87F0`, N64), controlled before/after measurements on the exact judge (`fast_judge.py` and live app `compiler_experiments` + `suggest`).
