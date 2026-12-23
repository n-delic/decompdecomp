---
title: old agbcc handle resolve, a base temporary assigned after the test
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:

A 64-instruction GBA leaf that resolves a heap handle from a fixed slot and sets an object's animation state in
three ranges of its argument. old_agbcc -mthumb-interwork -O2. Saved best (m2c draft): 425, with the base read
into a pointer temporary inside the test: `if (p != NULL) { temp = (void *) D; p = *p + (u32) temp; }`.

The source change, and the measured result before and after (scores, the judge used):

The staged resolve (slot and base addresses in locals, base read in `do { } while (0)`, dead bit 16 test of the
offset) with `temp = (void *) handle_base;` after the `if`: 0 (app judge). The same assignment kept inside the
`if`, before the offset load: 1165. decomp-repair #4880 adds this shape to `thumb_handle_resolve_draft_staged`.

Failed experiments that would otherwise be repeated:

All families of prove_chain: no child of 1370 improved on 425.

What is controlled evidence and what is one function:

One function.
