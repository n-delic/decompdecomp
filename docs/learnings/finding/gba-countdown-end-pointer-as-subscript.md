---
title: A walked-down end pointer written as base[n] (old_agbcc)
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-23
---

A 97-instruction GBA input-combo matcher, old_agbcc -mthumb-interwork -O2, judged by the app's judge. Inside an outer
`for`, an inner loop counts `n` down while it reads `keys[n]`. The target sets its walked pointer up (`keys + n*2`)
after the loop's other invariant move (a copy of another array's address to a stack slot).

The source change: `p = keys + n; do { p--; n--; ... *p ... } while (n != 0);` became
`do { n--; ... keys[n] ... } while (n != 0);`: 260 -> 0, nothing else changed (controlled). The compiler builds the
same walked pointer from the subscript, but places its set-up after the hoisted invariants, where a hand-written pointer's
is placed before them (the placement rule is inferred from the two outputs, not read in loop.c).

decomp-repair `countdown_end_pointer_subscript` (#5131) does this rewrite; the library's `pointer_index_int_form`
alone reached 120 on the same source.
