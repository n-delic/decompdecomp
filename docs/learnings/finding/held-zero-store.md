---
title: a zero the target loads early is a local set where it loads
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

A GBA game, `old_agbcc -mthumb-interwork -O2` (Thumb, no instruction scheduling). Two functions differed only in
where `movs rN, #0` sat: ahead of a pointer load that guards a run of zero stores, or ahead of the first OR
constant of a flag byte that is ORed twice around a zero store.

The source change, and the measured result before and after (scores, the judge used):

- Guarded clear: `z = 0;` before `p = obj->m18;`, the guarded stores store `z`. 215 -> 0 (72 instructions).
- Zero store between two ORs: `z = 0; t = 4; t |= obj->flags; obj->m20 = z; t |= 8; obj->flags = t;`.
  70 -> 0 (50 instructions).

decomp-repair `held_zero_store` offers both as `held_zero_store` and `held_zero_store_between_ors`.

Failed experiments that would otherwise be repeated:

For the OR shape, `obj->m20 = 0;` left as a literal with the OR split, and `obj->m20 = (z = 0);` ahead of the
split, did not match.

What is controlled evidence and what is one function:

Each shape is one function, judged by the app.
