---
title: Shared induction and backward-goto allocation in SN GCC
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-05
---

A 294-instruction record-processing function needed the same induction register in two sequential
loops. Its original saved candidate scored 70. Sharing the counter alone scored 170, and spelling
out the same accumulator update in both switch arms instead of using fallthrough brought that
variant to 145. Explicitly staging the entry argument's sign extension brought the combined
variant to 10. Both remaining differences came from routing the shift pair through a scratch
register before putting the result in the target register.

The exact version copied the signed halfword parameter directly to the key local. It retained
the shared counter and duplicate switch-arm update. The second loop was spelled as a backward
goto checked at the tail. The counter was initialized before the preheader's signed-halfword cast
and global base load. Within the guarded update, a separate signed word local carried the record
load into the addition. Under the same profile, the app's linked byte judge recorded 0.

Moving the preheader operands before the counter scored 65. Initializing the counter first
reduced that variant to 5 with the unstaged addition. Staging the guarded load then removed
the final difference. These measurements describe one function. A change in allocator weighting
from the second loop's shape is a hypothesis for the combined result. The backward edge and
staged local steer code generation, and the preheader load also depends on the base remaining
invariant across the scan. The existing counter-unification and loop-depth rewrites cover
individual ideas. This case alone leaves the conditions for composing all of them unproven.
