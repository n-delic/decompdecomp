---
title: A nested early return written as an inverted body, and one copied element through the member (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc
evidence: verified
date: 2026-12-22
---

A 43-instruction N64 changed-vector check (compare three floats through two pointers set from members, copy them,
call, set a field), `-G0 -mips3 -mgp32 -mfp32 -O2 -g`, judged by the app: 920 (without `-g`) -> 620 (`-g`) -> 0.

Two source changes, both needed:

- `if (A && B) { if (C) { return 0; } } BODY return 1;` -> `if (!((A && B) && C)) { BODY return 1; } return 0;`
  (alone 620 -> 300). The early-return spelling ends the guard in `bc1f; j end; move v0` where the target has one
  annulled `bc1tl end; move v0, zero`.
- `dst[2] = src[2];` -> `arg0->b[2] = arg0->a[2];` (alone 620 -> 320). The target copies the first two elements
  through the pointer registers and the third from the record's register.

decomp-repair rules `nested_guard_return_inverted_body` and `last_pointer_copy_through_members` (#4679) reach 0
from the saved best under `-g`. Not helping: writing every element through the members (1170), a `for` copy (1910),
a `result` variable or `goto end` for the early return (320).
