---
title: A batched exchange of field pairs is sequential swaps through one temporary (KMC GCC 2.7.2)
kind: finding
compiler: KMC GCC 2.7.2
evidence: observation
date: 2026-12-22
---

A 28-instruction N64 leaf that exchanges two 4x3 float blocks element by element and then two scalars
(`-G0 -mips3 -mgp32 -mfp32 -O2`; the same with `-g`). The target loads the second side of three pairs before storing
any of them, and m2c drafts it that way (`t1 = B1; t2 = B2; t3 = B3; B1 = A1; ...; A1 = t1; ...`), score 725.

The source is the four swaps in sequence, first side first (`t = A1; A1 = B1; B1 = t;`), with the closing swap using
the same `t`: 0 on the draft, goto loop and `M2C_FIELD` accesses kept. A typed `f32 a[4][3], b[4][3]` record in an
indexed `for` loop is also 0. GCC's scheduler does the batching.

Failed forms: the second side read first (120); a flat `f32 *` indexed as `p[i + 12]` (120, one extra
`move $a2, $a0`); a temporary per swap (590); separate temporary for the closing swap only (25).

Library rule `batched_swap_sequential` writes all of it in one child. One function.
