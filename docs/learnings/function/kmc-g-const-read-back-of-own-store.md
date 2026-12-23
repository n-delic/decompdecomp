---
title: A const read of the output just written moves the read-back (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 61-instruction N64 2D normalize that writes the unit vector to an output pointer, reads it back, and writes a given
default when the input is too short or the result is zero. The target has empty delay slots after `jal`, so `-g`.
The saved draft under `-g` scored 465: its `add.s` chain had a `nop` after each `lwc1`, the two `mul.s` results sat
in swapped saved registers and the `swc1` of the first product came after `mtc1 $zero`.

The source change, and the measured result (app's judge):

- `*(const f32 *)out` (an m2c field macro with a `const` pointer type) on the read-back of the value just stored,
  written without `const`: 465 -> 200. A const-adding repair had put it there, on an object the function writes.
- The loads and the sum of squares on one source line: 200 -> 0 (`debug_product_operands_line_join`).
- Each alone: 200 and 265. A typed rewrite (two-float records, shared default block behind `goto done`) is also exact.

Rule: `written_read_unconst` (decomp-repair).

Failed experiments that would otherwise be repeated: a `const` input record with a non-`const` one gave 600 (the input
pointer does want `const`); declaration order of the locals changed nothing.

What is controlled evidence and what is one function: one function; the effect of `const` is the known unchanging-load
marking (`const_pointer_parameter`), seen here in the harmful direction.
