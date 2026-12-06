---
title: libgcc __divdi3: the last register row is longlong.h's inline-asm umul_ppmm
kind: finding
compiler: SN64 GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2
evidence: controlled
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

libgcc's `__divdi3` (with `__udivmoddi4`, `__negdi2`, `__clz_tab`) in an N64 game, built with SN64 GCC 2.8.1
(`-G0 -mips3 -O2`). libgcc2.c and longlong.h's generic `__udiv_qrnnd_c` and `count_leading_zeros` compile verbatim; the
mips `umul_ppmm` is inline asm (`multu %2,%3` with `=l`/`=h` outputs).

The source change, and the measured result before and after (scores, the judge used):

With umul_ppmm written in C (`do { w.ll = (UDItype)u * v; } while (0)`), the best is 10: the product's low word lands in
`$a1`, the target's in `$t0`. Compiled by hand with cc1n64 (sn-n64-281) and the longlong.h asm in its place, the output
puts it in `$t0` as the target does. greg: in C the low word's pseudo conflicts only with v0/v1/a0/a2/t3/t4/t6/t8, so
`$a1` is the first free register; the asm's output pseudo is born at the asm insn, which sched1 may place before the
second `udiv_qrnnd` multiply (an asm output pseudo has no hard hi/lo dependence), so it also conflicts with `__d0` (`$a1`)
and `__m` (`$a3`) and takes `$t0`.

Failed experiments that would otherwise be repeated:

24 spellings of the C stand-in (truncation, UDItype shifts, union pointer, double fences, staged low copy, m0 declared
first or `register`): all 10 or worse; the generic 4-multiply umul_ppmm cannot produce the single `multu`.

What is controlled evidence and what is one function:

Controlled: the same preprocessed source with only umul_ppmm swapped, compiled by the same cc1. The app's judge refuses
inline asm, so the function is SDK code to set aside, not a C match.
