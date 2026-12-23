---
title: KMC GCC 2.7.2 loads a remainder-subscripted table through $at unless the index is kept in a local
kind: finding
compiler: KMC GCC 2.7.2
evidence: verified
date: 2026-12-23
---

A 265-instruction N64 function, `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. `f(T[p->n % 3u], ...)` compiled to
`lui $at; addu $at, $at, $a0; lw $a0, %lo(T)($at)` with the dividend and remainder in other registers than the target.

`f(T[idx = p->n % 3], ...)`, or `idx = p->n % 3;` on its own line, gives the target's `lui $a0; addu $a0, $a0, $v0;
lw $a0, %lo(T)($a0)`: 50 -> 0 (the app's judge).

Did not help (all stayed at 50): `*(T + p->n % 3)`, the byte-offset cast spelling, a `(*(s32 (*)[3]) T)` view, a one-member
record view.

One function. The rewrite is decomp-repair's `remainder_subscript_index_local` rule.
