---
title: a reader of two sign-magnitude 24-bit offsets reuses its scratch and result locals (old_agbcc)
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A GBA function of 34 instructions reads two 24-bit magnitudes (a byte and a halfword) from a fixed-address struct,
negates each by a flag bit (`lsls r1, r3, #31; cmp`, then `lsls r0, r3, #30; bge`), and stores them.

The source change, and the measured result before and after (app judge scores):

- Saved best (m2c spellings) 395; a typed struct read 445; `q = p;` after the first value 325.
- One local reused for the high halfword, the shift result and the second value; a second local reused for the low byte,
  the flags byte and then the struct pointer (`b = (u32) p; ((struct S *) b)->yHi`): 55.
- Two nested `do { } while (0)` around `x = t << 8; do { b = p->xLo; x |= b; b = p->flags; } while (0);`: 0
  (decomp-repair rule `thumb_split_word_merge_nested_fence`).

Why (from the `-dl -dg` dumps): global.c orders pseudos by loop-weighted uses over live length, and avoids r1 for those
conflicting with the second parameter (which arrives in r1). The merged value must be allocated before the two reused
locals, and a byte load lands in r3 only when it belongs to a multi-block pseudo (a single-set byte local takes r1).

Failed experiments that would otherwise be repeated:

- `u8`/`s32` bit-field spellings of the flag tests (325-975).
- One reused local for some of the byte loads only (10: the other byte stays in r1).
- No-op statements to add uses (`x &= 0xFFFF;`, `x += 0;`): removed before allocation is affected (55).

What is controlled evidence and what is one function: one function.
