---
title: IDO -O2 float constant multiply operand order via preceding call-argument assignment
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

## Case

`aero-fighters-assaul` `func_8031FF28` (69 instructions, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).
A HUD widget constructor (similar to `initHudGauge`) that allocates `0x11C` bytes if `arg0 == NULL`, calls `initHudBase` and `SystemHeap_RunBlockFunc8(gauge + 0xEC, 4, 0xC, &func_8028A440)`, initializes fields, invokes a virtual method passing `1.0f` (`0x3F800000`), and then stores `(s16)(1.0f * 255.0f)` into 8 `s16` color fields (`0x76..0x7C`, `0xE0..0xE6`) plus `*(s16 *)(gauge + 0x8A) = 1` and `*(f32 *)(gauge + 0x64) = D_8034791C`.

The saved best (score 477) kept m2c temporaries (`arg0_in`, `var_s0`, `temp_v0`, `sp20`, `temp_a0`, `temp`, `temp_v1`, `k_255p0`, `temp_ft4`), inflating the stack frame to `0x48` instead of `0x28`.

## Source change and measured results

Measured with the app's `fast_judge.py` and confirmed byte-identical via MCP `compile_and_diff`:

1. Clean rewrite modeled on `initHudGauge` using a single `u8 *gauge` parameter and `(s16)(1.0f * (0, 255.0f))`: **477 → 62** (frame `0x48 → 0x28`).
2. Group `{ *(s16 *)(gauge + 0x9C) = 0x1CF; *(s16 *)(gauge + 0xA6) = 1; }` in a same-line block: **62 → 32**.
3. Move `*(s16 *)(gauge + 0x8A) = 1;` after the first color store `*(s16 *)(gauge + 0x76)`: **32 → 22** (2 stack-offset rows on `sp20` at `0x24($sp)` vs `0x20($sp)`, 2 operand rows `lui 0x437f`/`0x3f80` swapped).
4. Declare `f32 one;`, assign `one = 1.0f` inside the preceding virtual call's argument, and write `(s16)(one * 255.0f)` for the 8 color stores: **22 → 0** (fixes both the `0x20($sp)` spill slot and the `lui 0x3f80` -> `$f6`, `lui 0x437f` -> `$f8` load order in one step).

## Failed experiments

- `f32 one; one = 1.0f; ... one * 255.0f` after the call: **665** (IDO folds `one * 255.0f` to constant `255`).
- `f32 k = 255.0f; ... k * 1.0f` or `255.0f * one` or `(0, 255.0f) * 1.0f` or `(0, 1.0f) * (0, 255.0f)`: **20** (prevents constant folding, but IDO loads `0x437f` into `$f6` before `0x3f80` into `$f8`).
- `(0, 1.0f) * 255.0f`, `255.0f * (0, 1.0f)`, `(f32)(0, 1.0f) * 255.0f`: **665–707** (folded).

## Scope and automation

Single-function observation on `ido-7.1 -O2 -mips2` (compiler mechanism is a hypothesis, not confirmed in compiler source).
Automated as the Rust-only `decomp-repair` family `ido_call_arg_float_const_assign`.
