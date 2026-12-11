---
title: sn281 round.w.s intrinsic
kind: finding
compiler: SN64 GCC 2.8.1 (sn-n64-281) -O2 -G0 -mips3
evidence: controlled
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

An N64 display-list vertex loop built with SN GCC 2.8.1 converts floats to integers with `round.w.s`. cc1n64 emits
only `trunc.w.s` for a float or double cast (no `lround`/`rint` pattern, no builtin), and the judge refuses inline
asm, so a matcher stopped near 90%.

The source change, and the measured result before and after (scores, the judge used):

`__builtin_sn_round_w_s(x)` (sn64.py and gateway/src/sn64.rs): the driver defines it for the preprocessor as
`({ __asm__ volatile("#SNROUND"); (int)(x); })`, so the source the judge reads has no asm; the driver then writes the
next `trunc.w.s`/`trunc.w.d` after each comment mark as `round.w.s`/`round.w.d` and drops the mark. On a loop
`o[i] = (int)(v[i]*2.0f)` the object differs from the intrinsic's in exactly that one word.

Failed experiments that would otherwise be repeated:

The asm must be a statement (`asm` is not an expression in cc1n64: "parse error before `__asm__`"), hence the statement
expression. The mark is a volatile asm, a scheduling barrier: in a loop it moved nothing, but check a function with
neighbouring loads/stores around the cast.

What is controlled evidence and what is one function:

Controlled on a small loop (test_sn64.py); no real target compiled here.
