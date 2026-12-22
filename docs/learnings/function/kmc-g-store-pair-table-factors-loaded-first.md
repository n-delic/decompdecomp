---
title: two stores of table products load both table values before the first store (KMC GCC 2.7.2 -g)
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-22
---

A 51-instruction float leaf that writes two values through pointer parameters, each a sine-table entry times record
fields, with zeros for a NULL record. KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g` (the project's flags plus `-g`).

Target shape: `beqz` with `addiu $sp, $sp, -8` in its slot, the NULL arm last (`if (obj != NULL)`), `lwc1` of the
second table entry immediately followed by `swc1` of the first product, and a `nop` after the first table `lwc1`.

Saved best 1055 (`-O2`). Under `-g` with the arms turned round: 375. Both table reads in `f32` locals before the first
store: 80 (register rows only), then 0. The exact C reads the table by index into locals:
`x = G[((s32) (t * 200000.0f) >> 4) & 0xFFF]; y = ...; *a = x * p->k * p->m;`.

Failed: without `-g` the exact C scores 410 (a missing `nop` and a different epilogue); `x *= k; x *= m;` as separate
statements scored 655 and worse; one shared `x` for both table reads 835 and worse.

The load-both-first step is decomp-repair's `store_pair_table_factors_first` rule (#4717), one function's evidence.
