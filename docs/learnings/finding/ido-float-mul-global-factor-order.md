---
title: IDO puts an indirect-load factor first in a float multiply; a global read as k[0] lets source order decide
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 58-instruction N64 function (IDO 7.1, flags above) that resets a matrix, copies a position from an indexed record
and rotates the matrix twice by a field scaled from degrees to radians: `g(m, D * o->a[o->idx], 0x7A)`, with `D` a
pool constant `0.017453292f`. The target loads the constant first (`$f10`), then the field (`$f16`), and multiplies
`mul.s $f18, $f10, $f16`. Every spelling with `D` a plain `extern f32` loaded the field first into `$f10`: 4
register rows, score 20.

The source change, and the measured result before and after (scores, the judge used):

`extern f32 D[];` and `o->a[o->idx] * D[0]` (both constants), app judge: 20 -> 0. `(&D)[0]` behaves the same.
Snippets under `compile_snippet.py ido-7.1` show the rule: a commutative float multiply of an indirect load (a field
through a pointer) and a direct load (a plain global or a literal) always puts the indirect load first, whatever
the source order. Once both factors are indirect loads the source order decides, and here the field written first
gave the constant-first code. Neither the array view nor the factor swap moves the score alone, so a greedy chain of
`scalar_global_array_view` and `float_mul_operand_swap` cannot reach it; decomp-repair's
`float_mul_global_array_factor` offers both at once.

Failed experiments that would otherwise be repeated:

Swapped factors, a `0.017453292f` or `3.1415927f / 180.0f` literal, `(f32)` casts, f32 locals for the field, the
constant or the product (35-40: the local gets a colored `$f0`), pointer and raw-offset spellings of the field, a 2D
or record array for the fields, `u32` index, `-D * -x` (500), ido-5.3 (same 20), -O3/-g3 (worse). The callee takes
three arguments (its matched callers); that alone left the score at 20.

What is controlled evidence and what is one function:

One function matched; the operand-order rule was reproduced in standalone snippets with ido-7.1.
