---
title: A two-level table fill: m2c's byte cursors are two subscripts and two do loops (KMC GCC 2.7.2 -g, 130 -> 0)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

An 80-byte N64 leaf that stores one float into every element of a `[13][5]` table. m2c drafts two byte cursors (the
outer stepped `0x14`, the inner `4`) and the inner loop as a `goto`. Plain nested `for` loops over `f32 D[13][5]` with
`u32` counters, under `-g`, are exact (the app's judge, 0).

From the draft itself two changes are needed together: the inner `goto` loop as `do {} while`, and the stores as
`((struct { f32 e[0x14 / sizeof(f32)]; } *) &D)[i].e[j]` in place of the cursors. decomp-repair's rule
`nested_fill_cursor_rows` makes both in one child (130 -> 0, the isolated judge).

Failed experiments, all from the draft under `-g` (scores):

- The loop form alone, cursors kept: 130.
- The indexing under the `goto` inner loop: 550.
- `for` loops keeping the cursors: 460.
- A flat `D[i * 5 + j]`: 1105.
- `((f32 (*)[5]) &D)[i][j]`: 635, where the record with an array member is exact.
- `s32` counters for the two `u32`: 1230.

One function; the alternatives are controlled comparisons on it.
