---
title: const reads and -g give a vector length its delayed prologue (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:
A 30-instruction N64 function that takes the squared length of a three-float vector read through its pointer argument
and returns a square-root call's result, or a small constant. The target reads through `$a0` and compares before
`addiu $sp` and `sw $ra`, with `sw $ra` in the branch's delay slot. Profile before:
`-G0 -mips3 -mgp32 -mfp32 -O2`; exact profile: the same plus `-g`.

The source change, and the measured result before and after (scores, the judge used):
The app's judge. The saved C (`*(f32 *)((u8 *)arg0 + K)` reads) scored 580.

- `-g` alone: 480 (nops between each `lwc1` and its `mul.s`).
- `const` on the reads alone (`*(const f32 *)...`, rule `const_pointer_parameter`, or `const Vec *v` with `v->x`): 430.
- Both, the reads on separate lines: 300 with cast reads, 0 with a `const` record parameter.
- Both, with the body on one line (family `ido_same_line_block_collapse`): 0.

A store to the stack and a load through a pointer conflict for GCC 2.7.2's scheduler unless the load is marked
unchanging, which `const` on the pointed-to type does (`true_dependence` in `sched.c`; the stack pointer counts as a
varying address). That is why no statement order moves the loads above `sw $ra`.

Failed experiments that would otherwise be repeated:
A record parameter without `const` compiles the same as the casts (580). `const void *arg0` with plain casts changes
nothing: the `const` has to be on the type the load reads through.

What is controlled evidence and what is one function:
One function. The scheduler rule is read from the compiler's source; the scores are measured.
