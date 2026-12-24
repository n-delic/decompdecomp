---
title: an IWRAM base written as a literal address is built with movs and lsls, not pool-loaded
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-24
---

A GBA actor state routine (262 instructions, `old_agbcc -mthumb-interwork -O2`) rebases a handle held in a record
member on the word at `0x03000000`. The target loads that address from the literal pool.

Source change, app judge: `*(u32 *)0x03000000` compiles to `movs r0, #0xc0; lsls r0, r0, #0x12` (the literal spelled
directly scored 470 in the finished source). A named symbol (`extern u32 D_03000000;`) gives the pool load (0).

From the m2c draft (2780), holding the slot's address and the named base in locals, reading the base in a
`do { } while (0)` and adding the never-true bit 16 test took it to 2080 (decomp-repair #5255). A typed rewrite with
that resolve written in place in the function body was exact.

Failed experiments: the same statements inside a `static inline` resolver that returns the pointer (best 400), and
`prove_chain --families all` on that source (763 children, none better).

One function.
