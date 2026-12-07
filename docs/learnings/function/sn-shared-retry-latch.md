---
title: SN GCC shares a retry increment and an alternate row latch
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 routine retries a bounded search after adding two to a candidate.
Invalid rows advance a separate, outer counter. The saved C at linked score
45 repeated the candidate increment on the retry edge and staged the outer
increment before its shared label.

The matching source gave the existing candidate increment a label and jumped
to that assignment from the retry edge. Each exit from the row checks now
computes and assigns the outer increment at the existing common label.
The relevant paths kept the old outer counter until that label, so they
advance it once as before. The fallback byte store retained its value of 14,
with the literal first assigned to a scratch local. The row-check block
used a single-iteration loop in place of an unused label and dead jump.
The app verified score 0 under the same compiler profile.

The archived 45 and 0 sources establish the result of the combined edits.
The existing nested scopes around a row check make the allocation effect
case specific. No separate measurement establishes the contribution of
each edit.
