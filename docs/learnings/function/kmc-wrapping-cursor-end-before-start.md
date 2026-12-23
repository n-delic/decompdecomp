---
title: A wrapping cursor's end local set before the cursor's start (KMC GCC 2.7.2 -g)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 60-instruction leaf, a point-in-convex-polygon test: a cursor walks an array of `{f32 x, y}` and wraps to the start,
a trailing cursor follows it, two stack vectors, an early `return 0` in the loop. Saved best 1666 (m2c's goto loop),
matched at 0 by a typed rewrite.

The last differences were the loop setup:
- `move $a2,$a1; move $t0,$a2` is `cur = points;` then a trailing `prev = cur`. Written as two adjacent statements,
  cse swaps them (`prev = points; cur = prev`). `for (i = 0, prev = cur; ...; prev++, i++)` keeps the order
  (540 -> 65 with rule `stepped_start_into_for_header`).
- `addu $t2,$a1,$v0` is the end built from the parameter. Written inline in the loop (`cur == points + count`) the
  hoisted bound is built from the trailing cursor (`addu $t2,$t0,$v0`). `curEnd = points + count;` set *before*
  `cur = points;` gives the target (65 -> 0, rule `wrapping_cursor_end_local`). Set after the start it is built
  from `cur` (`addu $t2,$a2,$v0`).

One function; no controlled test beyond the source changes above.
