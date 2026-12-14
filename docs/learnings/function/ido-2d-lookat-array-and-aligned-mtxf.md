---
title: IDO 7.1 2D LookAt struct array and 8-byte-aligned MtxF union
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-14
---

## Function and compiler
- `aero-fighters-assaul` `func_802219B8` (93 instructions), compiled with `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- Saved best (score 69) had 4 stack-offset diffs (`addiu $a0, $sp, 0x54` vs `0x38`, `sp68[0..2]` at `0x3c..0x44` vs `0x68..0x70`) and 13 regalloc diffs in the second `gSPLookAtY` display-list write (`$v1` vs `$t5` chain).

## Source change and measured result
Three changes together moved the exact judge (`fast_judge.py` and MCP `compile_and_diff`) from **69 → 0 (byte-identical)**:
1. Merged the split m2c stack arrays (`s32 sp38[8]`, `f32 sp48[3]`, `s32 sp68[3]`) into a single 8-byte-aligned union (`typedef union { f32 mf[4][4]; s64 align; } MtxF;`) matching libultra's `Mtx` alignment, and updated the callee's prototype arguments 1..3 from `s32` to `f32` (MIPS o32 passes `f32` in `$a1..$a3` after a pointer `arg0`).
2. Promoted the double-buffered 2D byte-stride buffer `extern char D_80273BC8[]` (`+ (idx * 0x3C0) + (slot << 5)` and `+ 0x10`) to a typed 2D struct array `extern LookAt D_80273BC8[][0x1E];` with `Light l[2]` (`0x10` bytes each), indexed as `&D_80273BC8[idx][slot]` and `&D_80273BC8[idx][slot].l[1]`.
3. Rewrote the raw display-list cursor advances (`p = DL; temp = p; DL = temp + 8; *(s32 *)temp = ...; *(u8 **)(temp + 4) = ...;`) into block-scoped `{ Gfx *_g = DL++; _g->w0 = ...; _g->w1 = ...; }`.

Implemented as Rust-only `decomp-repair` family `ido_2d_struct_array_mtxf` (RetroReversing/decomp-repair#3334), whose combined child reproduces **69 → 0** directly from `start/best.c`.

## Failed experiments
- Merging `sp38/sp48/sp68` into a plain 4-byte-aligned `f32 sp38[4][4]` AND using `* 0x3C0` in both display-list writes regressed to **2146**: IDO placed `f32[4][4]` at `0x3c($sp)` with frame `-0x80` (4-byte alignment instead of 8-byte), and CSE'd the repeated `* 0x3C0` constant into `addiu $t0, $zero, 0x3c0; multu` instead of shift-add strength reduction (`sll 4; subu; sll 6`).

## Scope of evidence
- One function (`func_802219B8`), verified byte-identical in the app's exact judge and reproduced in one step by `decomprepair run ido_2d_struct_array_mtxf`.
