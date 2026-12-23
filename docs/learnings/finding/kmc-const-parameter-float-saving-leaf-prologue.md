---
title: A const float parameter lets loads pass a leaf's float register saves (KMC GCC 2.7.2 -g)
kind: finding
compiler: KMC GCC 2.7.2 -O2 -g -fno-strength-reduce
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
A 66-instruction N64 transposed 3x3 matrix product looped over three vectors. The target reads two matrix words through
`$a2` above `addiu $sp`, then each `sdc1 $f2x` is followed by the `lwc1` into that register. It keeps one output pointer
and one input pointer (no derived induction variables, so `-fno-strength-reduce`) and pads multiplies (`-g`).

The source change, and the measured result before and after (scores, the judge used):
The matrix parameter as `const f32 *`: 665 -> 245 (app judge). The counter's `i = 0` moved into the declarations
(`for_init_to_declaration`): 245 -> 0. Without `const` the whole prologue stays above every load.

Failed experiments that would otherwise be repeated:
The function's earlier profile (no `-g`, strength reduction on) scored 1100 to 2370 for every spelling; copying the
matrix into a struct or array scored over 7000.

What is controlled evidence and what is one function:
One function: the match. `const_pointer_parameter` now fires on a float-register-only leaf (decomp-repair #5076).
