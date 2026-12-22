---
title: a member read's sum named inside a difference, and the difference's far field read first (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 69-instruction track sample update of an N64 racing game: two calls, a height difference between two linked points
scaled by `1.0f - t`, and an arm that adds `(count - (index + 1)) * limit`.

The source change, and the measured result before and after (scores, the judge used):

The app's judge, from the recorded -g attempt at 410.

- `count - (p->index + 1)` folds to `(count - p->index) - 1` (`addiu -1`). Naming the sum inside the expression,
  `count - (n = p->index + 1)`, keeps `addiu $v0, $v0, 1; subu $v1, $v1, $v0`: 410 -> 30.
- `low = a->h; d = (b->h - low) * k;` loads a's field first; the target loads b's pointer and field first. Reading
  b's into a local before both, `far = b->h; low = a->h; d = (far - low) * k;`: 410 -> 380.
- Both: 0. Library rules `field_read_sum_named_in_difference` and `float_delta_far_read_first` (decomp-repair #4711).

Failed experiments that would otherwise be repeated:

With the far field read first, and no line reordering: the sum in a statement before (`n = p->index + 1;` then
`count - n`) computes it before the call into a saved register (530); a `static inline` getter for `index + 1` 530;
`(s16)` on the sum 260; unsigned or record-member `count` 380.

What is controlled evidence and what is one function:

One function. That fold() stops at an assignment node is the known `named_sum_difference` behaviour; not re-read in
the compiler source here.
