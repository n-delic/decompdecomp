---
title: m2c's literal IWRAM addresses as named externs, with G -= G >> k
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
---

A 46-instruction GBA function with no calls: when a state byte is 3, two halfword counters lose a 128th of themselves
(`x -= x >> 7`) and are copied into two objects reached through a fixed pointer block; then one of two stores through
that block follows an `if`/`else` on a flag bit. The m2c draft writes every global as a literal address
(`*(u16 *)0x03000B52`, `M2C_FIELD((void *)0x03003E30, ...)`).

The source change, judged by the app (`decomp judge-worker`), from the draft (4130):

- Each edit alone: literal addresses as `extern` symbols, the pointer block as a record: 4190. The counters written
  `a = G >> 7; G -= a;` with the later stores reading the global again: 3530.
- Both: 2525. With the trailing `if`/`else` storing straight into `block.m18->field` (no merged result local): 1435.
- With the stores inside the first `if` also through record members: 0.

Failed: the saved search best (1120; nested `do {} while (0)` and a local holding a literal address) has no improving
child under `prove_chain.py --families all`. Its symbol-only rewrite scored 2300, and the chain stops at 1655.

One function. Repair request 1798031787-a42d asks for these edits as one child.
