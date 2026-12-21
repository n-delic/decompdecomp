---
title: IDO 5.3 -O2 float-truncation add staging and (u32) CSE spill
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

`aero-fighters-assaul/func_802BA8A4` (renamed to `drawHudIconQuads`, 358 instructions, N64). Default project compiler was `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712` (saved best score 491, frame `-0xA8` vs target `-0x68` due to 17 m2c `spXX`/`temp_*` locals). The target emits `move $a3, $t9` x2 after `sll` for shift-to-arg, matching `ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (like 132+ sibling functions in the same project).

The source change, and the measured result before and after (scores, the judge used):

Measured with `fast_judge.py` (`ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`) and confirmed byte-identical (`score 0`, 358/358 instructions) via `suggest`:

1. Clean faithful rewrite with 4 locals (`f32 inv; s32 size; s32 y; s32 u0;`) and `1 * inv` (int `1` promoted to `f32`, preventing IDO's `1.0f * x` fold) + `((u32)(0x15 - arg6) + 0x17) << 5` (casting `(0x15 - arg6)` to `u32` prevents cfe constant-folding `(0x15 - arg6) + 0x17 -> 0x2C - arg6` while letting uopt CSE `0x15 - arg6` into a compiler spill slot `0x44($sp)` instead of allocating a 5th user-local home slot that shifts every spill by 4 bytes): **2501 -> 145** (0 stack diffs, 29 regalloc rows).
2. Stage the truncated float expression before the call (`y = (s32)(1 * inv); ... arg2 + y;` and `y = (s32)(7.0f * inv); ... arg2 + y;`): **145 -> 0** (byte-identical).
   - Hypothesis (unverified in compiler source): writing `arg2 + (s32)(float_expr)` inline in a call argument causes IDO 5.3 to emit `addu $a1, $t2, $t3` with the `mfc1` result first instead of `arg2`, rotating its round-robin temporary allocator (`$t0..$t9`) for the rest of the function. Staging `y = (s32)(float_expr);` and passing `arg2 + y` keeps `arg2` first in `addu` while letting `y` die before the call so spill slots stay in argument order.
   - Implemented as Rust-only `decomp-repair` family `ido_float_trunc_add_stage` (PR RetroReversing/decomp-repair#3798); verified `decomprepair run ido_float_trunc_add_stage` takes the 145-score seed directly to **0**.

Failed experiments that would otherwise be repeated:

- Declaring `s32 d = 0x15 - arg6;` as a 5th local (top-level or block-scoped, or `register s32 d`): IDO 5.3 stores `d` to a user-local home (`0x5C($sp)`/`0x58($sp)`) instead of uopt spill `0x44($sp)`, shifting all uopt spills down by 4 bytes (score 484 / 261).
- Rewriting to `y = arg2; y += (s32)(1 * inv);` before the call: fixes `addu` operand order (**145 -> 6**), but makes `y` live across the call before the first argument `arg1 - 0x22`, swapping their spill slots (`0x54($sp)` vs `0x50($sp)`).
- Writing `(s32)(1 * inv) + arg2` or `arg2 + (s32)(1 * inv)` inline: both compile to identical `addu $a1, $t2, $t3` (score 145).

What is controlled evidence and what is one function:

- Controlled on `func_802BA8A4`: switching `arg2 + (s32)(...)` to `y = (s32)(...); ... arg2 + y;` alone (all other lines identical) drops the exact judge score **145 -> 0** under `ido-5.3 -O2`, and `ido_float_trunc_add_stage` reproduces the 145 -> 0 step automatically.
- Single-function observation: the `(u32)(C1 - x) + C2` CSE-spill idiom and the 4-local frame layout were verified on this function.
