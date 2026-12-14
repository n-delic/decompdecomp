---
title: IDO u8 return type narrowing for byte-returning countdown loops
kind: finding
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:
`aero-fighters-assaul` `func_8021C52C` (32 instructions, N64) searches a float array backwards from `count` down to `1` and returns the 1-based byte index (`0xFF` if `arr[count - 1] <= arg1`, `i` if `arr[i - 1] < arg1`, else `0`). The project default profile was `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`; the function was actually compiled with `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`.

The source change, and the measured result before and after (scores, the judge used):
1. Replacing m2c's `s32` masked `do-while` loop and phantom wide local (`score 125` under `ido-7.1`) with a typed struct, `f32 *arr = arg0->arr; u8 n = arg0->count;`, and `for (u8 i = n; i > 0; i--)` scored `675` while the function return type remained `s32`.
2. Narrowing the function return type from `s32` to `u8` (implemented as the Rust-only `decomp-repair` family `return_type_narrow_u8`) dropped the score from `675 -> 15` under `ido-7.1` (exact same 32 instructions, only the 3 loop-latch register assignments differing) and from `275 -> 0` (exact match) under `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (verified via `fast_judge.py`, `compiler_experiments`, and `suggest`).

Failed experiments that would otherwise be repeated:
- Keeping `s32` return type with `u8` loop counter scored `675–850` under `ido-7.1`.
- Loading `u8 n = arg0->count;` before `f32 *arr = arg0->arr;` scored `60` under `ido-7.1` instead of `15`.
- Using `while (i > 0)` or `i != 0` instead of `for (i = n; i > 0; i--)` scored `230–580`.
- `ido-7.1-ncc` scored `215` on the exact `ido-5.3` source.

What is controlled evidence and what is one function:
Controlled single-edit measurement on one function (`func_8021C52C`): changing only `s32 func_8021C52C(...)` to `u8 func_8021C52C(...)` via `decomprepair run return_type_narrow_u8` moved `ido-7.1` from `675 -> 15` and `ido-5.3` from `275 -> 0`.
