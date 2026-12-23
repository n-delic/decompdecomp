---
title: old agbcc, m2c gives a merged flag tail one constant for both arms
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 60-instruction GBA update function, old_agbcc -mthumb-interwork -O2. Two arms each set a flag bit and clear a field; the
compiler cross-jumped the shared `*flags |= K; field = 0` tail, so one arm is `movs r1, #K1; b TAIL` and the other loads
`#K2` and falls in. m2c wrote `goto block_N;` into the other arm's `*flags |= K2`, so the first arm ORs the wrong
constant: the draft is a different program.

The source change, and the measured result before and after (scores, the judge used):

Each arm writes its own `*flags |= K; field = 0;` with K read from the `movs` before the branch: draft 815, 0 on the first
compile of a typed rewrite (app judge).

Failed experiments that would otherwise be repeated:

prove_chain --families all on the draft: no child of 362 improves (no family reads the constant from the assembly).

What is controlled evidence and what is one function:

One function, two merged pairs in it (2 became 4, 0x10 became 8).
