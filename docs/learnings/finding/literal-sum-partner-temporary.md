---
title: A sum's literal stays with the term it was staged with
kind: finding
compiler: sn-n64-281 -O2 -mfp64
evidence: controlled
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

The same 714-instruction N64 model loader (SN64 GCC 2.8.1 `-O2 -mfp64`) sizes a buffer as
`size = 0x1C + n0 * 4 + n0 * 12 + n1 * 60` (`n0`, `n1` cast to `u16`). The target adds the literal to the first product
(`sll $v0, $v1, 2; addiu $a0, $v0, 0x1c`); every one-expression spelling put the `addiu 0x1c` on the second product.

The source change, and the measured result before and after (scores, the judge used):

`{ s32 t = n0 * 4 + 0x1C; size = t + n0 * 12 + n1 * 60; }`: 3590 -> 3395 with the standalone judge (the app's saved
score 3215 -> 2795). decomp-repair `literal_partner_temp` (#2831) offers it, one child per partner term.

Failed experiments that would otherwise be repeated:

Reordering or regrouping the one expression (`(0x1C + a) + b + c`, `a + 0x1C + ...`, `sizeof` spellings, unsigned
literals) left the literal on the second product. Staging through the destination itself (`size = n0 * 4 + 0x1C;
size += ...`, as `integer_chain_stage` and `sum_compound_steps` do) kept the pairing but lengthened `size`'s life and
moved four registers: 4225.

What is controlled evidence and what is one function:

One expression in one function.
