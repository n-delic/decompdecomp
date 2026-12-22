---
title: A walked byte pointer beside a counter was a 2D record subscript (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: controlled
date: 2026-12-22
---

A 44-instruction high-score insert loop (N64): it swaps one 8-byte entry down a 10-entry table. Built with
KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g` (the saved best was tuned under the project's flags without `-g`).

m2c showed GCC's strength-reduced pointer, `p = i * 8 + &D; do { t = arg2 * 0x50 + p; ...; i += 1; p += 8; }`.
The source subscripted a two-dimensional record array, `D[arg2][i]`, and GCC rebuilds the walked pointer and hoists
the row offset by itself.

- Plain typed rewrite, `i = arg1;` after the first call, no `-g`: 480. With `-g`: 320 (two saved registers swapped).
  `i = arg1;` before the call (`param_copy_hoist`): 0.
- From the saved best (620 under `-g`): the sum re-formed each pass, `t = (u8 *)&D + arg2 * 0x50 + i * 8;`: 60
  (`addiu $s3, $sp, 0x18` one row early), then the first use of `t` assigned inside the call's argument
  (`embedded_assign_first_use`): 0. decomp-repair rule `stepped_byte_pointer_resummed`.
- Failed: `((i * 8) + &D) + arg2 * 0x50` as written by m2c, re-formed without folding the pointer (704 as an
  `s32` sum of three terms); a block local `entry = &D[arg2][i];` (530).

One function; the rule's two controls (C without the shape) produce no child.
