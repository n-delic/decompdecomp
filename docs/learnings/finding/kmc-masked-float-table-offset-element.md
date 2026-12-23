---
title: A masked byte offset into a float table gives a smaller frame than the element subscript (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: controlled
date: 2026-12-23
---

A leaf that builds a 3x3 rotation matrix from three 16-bit angles and a 4096-entry sine table, compiled with
gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g.

`*(f32 *)((s8 *)&T + ((a >> 2) & 0x3FFC))` (m2c's form) and `((f32 *) &T)[((a) >> 4) & 0xFFF]` read the same bytes and
give the same table instructions, but only the element form reserves the target's frame (`-0x50`; the byte form
`-0x28`). App's judge, on otherwise identical C with element-order stores: 30 -> 0. decomp-repair rule
`masked_byte_offset_float_element`.

Failed: `((f32 *) &T)[((a >> 2) & 0x3FFC) >> 2]` (2925 on the m2c-ordered body).

One function; the two forms were compared as a controlled pair.
