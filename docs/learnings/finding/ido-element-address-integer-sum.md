---
title: IDO: an element address written as an integer sum (index-first shift in loops, base-first outside)
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-07
---


What the function (or case) looked like and the exact compiler and flags:

Two small functions of an N64 game built with IDO 7.1 (`-O2 -mips2 -G 0`), both with a saved best of 45 (register
rows only) after small-model sessions:
- a light-list builder: `gSPNumLights`, then a loop over 32-byte records emitting `gSPLight` for each enabled one;
- a matrix-stack push: `++depth`, an overflow message, then `copy_matrix(&stack[depth], m)` or
  `mul(&stack[depth], &stack[depth - 1], m)`.

The source change, and the measured result before and after (scores, the judge used):

Both were first rewritten plainly (GBI macros, a `Rec`/`MtxF` type; app judge through `fast_judge.py`):
- light list, `p = &D[i]; i++;` in the loop: 890 (uopt strength-reduces `i * 32` into a stepped pointer, an extra
  induction register and an `addiu` in the latch). `p = (Rec *)((i << 5) + (s32)D);` is 0. Base first
  `(s32)D + (i << 5)` was 15; `i * 32 + (s32)D` stayed 890 (the multiply is reduced like the index).
- matrix push, `&D[depth]`: 30 (the shifted index got the lower temporary, the target loads the base first).
  `(MtxF *)((s32)D + (depth << 6))` in both arms with `&D[depth - 1]` written as that sum `- 1` is 0. Index first
  stayed 30; the step inside the shift (`((depth - 1) << 6)`) was 420.

decomp-repair family `element_address_int_sum` offers the four spellings (index/base first, shift/multiply) for
every `&B[i]` site at once and for each site alone, with a constant step kept outside as pointer arithmetic.

Failed experiments that would otherwise be repeated:

Array index `&D[i]`, `D + i`, `i[D]`, `(u8 *)D + (i << 5)` (15), `(i * 32) + (u8 *)D` (890), an `if (i != 0)` arm
order (layout follows source order, worse), declaring the base `f32 *` with `* 16` (30). The earlier sessions'
notes: declaration orders, `register`, split temporaries, fences (all 45).

What is controlled evidence and what is one function:

One function each; the reading of uopt (strength reduction of array references only, temporaries numbered by
operand order) is a hypothesis from the output, as IDO's source is not public.
