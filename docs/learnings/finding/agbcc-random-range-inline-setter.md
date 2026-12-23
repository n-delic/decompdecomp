---
title: A random-range setter under old_agbcc: an inline helper, staged difference and the parameter's copy
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A 52-instruction GBA function that sets a member to a random value between two u16 globals (three arms: `a < b`,
`b < a`, equal), then two constant stores and a callback install. m2c's draft, saved best 890.

Exact source (0, first compile), taken from a matched sibling: `static inline u32 RandRange(u32 a, u32 b)` over
`static inline u32 RandN(u32 n)`, the result stored through `struct Obj *self = obj;`, and the following zero
store through `self` too.

Smallest edits of m2c's draft that give the same bytes:

| edit | alone | after the ones above |
|---|---|---|
| drop `(u16)` on the stored result (the target has no `lsls #16` before `str`) | 280 | 280 |
| `s32` copy of the u16 local at its load, `s32 diff = copy - a;` before the call | 615 | 5 |
| the next store goes through m2c's `void *copy = obj;` as well (the last row, `str r0, [r1, #0x48]`) | 885 | 0 |

Failed: making the loaded local `u32` or `s32` without staging the difference (1630); an `int n = hi - a;` staged
while the local stays u16 (815); the three-arm ladder in the body with `u32 a, b` but no `RandN` staging (2430).

One function. The three edits are decomp-repair rules (`thumb_word_store_untruncated`,
`thumb_halfword_difference_argument_staged`, `parameter_copy_next_member_store`, RetroReversing/decomp-repair#4944);
prove_chain with every family of the app's pinned library found no improving child of the draft (1186 judged).
