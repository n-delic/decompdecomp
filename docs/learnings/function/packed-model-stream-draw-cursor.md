---
title: Keep the packed model stream separate from the drawing cursor
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-11
---

A 417-instruction Nintendo 64 mesh renderer reads a signed word count followed by position records.
Its second stream has a signed face count before each run of face records. The saved best scored 435
under the project compiler. The retained SN64 profile above scored 30, with six register differences
while replenishing a display-list bucket.

A matched renderer had the same 31-instruction refill after mapping the pool, bucket index and cursor
registers and normalizing local branch addresses. Its source establishes the biased draw cursor, sets
the count, then reserves commands by subtracting from the pool pointer. Transplanting those three
operations fixed the six refill registers and changed two others, giving 75. A named pool base, a
branch-local signed page and a short local for the fallback head each retained those 15 differences.

In the 75 compile, the page offset and pool base had the same weights as in the 30 compile. The page
offset died at the non-refill head load. The allocator can propagate preferences from the instruction's
destination when the two pseudos have no conflict. The draw cursor's additional use for the reserve
store had created that conflict in the 30 compile. The page acquired preferences for both `$a0` and
`$a1` in the 75 compile, so the allocator reserved those registers and placed the pool base in `$a2`.

Separating the draw cursor from the model stream removed the `$a0` preference and made the entire refill
and later draw code exact. That version scored 340 because the traversal pointer moved from `$t0` to
`$a2`, which also changed the placement of an incoming parameter spill. Copying the draw cursor into the
old pointer at the refill join or reusing it at the outer loop tail worsened the score.

An adjacent matched renderer traverses the same count and position layout while retaining the original
`s32 *` model argument through both counts, the transition to the face stream and the outer advance.
Using that traversal on the split-cursor version gave 0, with the draw code still exact. A second linked
replay agreed, and the app saved the exact SN64 profile for the one function.
