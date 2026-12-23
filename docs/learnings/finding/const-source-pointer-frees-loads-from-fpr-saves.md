---
title: A const source pointer lets the FPR saves (`sdc1`) be scheduled after the loads
kind: finding
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

A 64-instruction straight-line float leaf (a quaternion to matrix converter) saving `$f20`-`$f28`, built with
KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. In the target, the first `lwc1` loads from `$a1` come before
`addiu $sp` and each `sdc1` sits just before the first write of its register. With a plain `f32 *` source the whole
prologue stays at the top: the second scheduler makes every load through the pointer depend on the stack saves.

`const f32 *quat` (or `const Quat *`) instead of `f32 *quat` removes that dependency (an unchanging memory read):
judge score 360 -> 0 with every other row already right. The library family `const_read` makes this edit.

Before it, the order of the product statements and of the declarations took 1325 -> 360; single and paired
statement moves stopped at 720, and a walk that keeps equal-score moves got to 360. `-O2` without `-g` is not this
function's build (missing `nop`s before `mul.s`).

The const effect is measured on this one function.
