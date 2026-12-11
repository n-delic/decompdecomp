---
title: SN GCC 2.7.2 shared-base slot addresses across a call
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0001 / sn-n64-272-0001-as0004), -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-11
---

An 892-instruction N64 menu routine reads a strided byte, passes it to a
function, then reads the byte again and stores it through a separate slot
address. Both reads use the same global pointer. The original reloads that
global after the call. The source preserves both pointer reads and both byte
reads, including the read after the call could have updated the data.

With the alternate assembler and the jump table already matching, the direct
array expressions left four differences. Both additions took the offset register
first. The final addition also overwrote the dead stride register, which changed
the base register of the following byte load. The exact child stages a signed
word index, reads the global base into an unsigned address local, and then
computes the stride. It updates the base local in place for the pre-call source
address. After the call it reloads the base, computes the destination address,
and updates the base again for the post-call source. The arithmetic stays
unsigned and the byte accesses remain through byte pointers. Eighteen
declaration and scope permutations of this statement order reached zero.

Reversing the two operands while retaining array expressions did not solve the
allocation. Reusing other existing integer locals as address carriers and
forming both addresses in independent address locals produced higher scores.
Within the exact statement order, all six declaration permutations worked.
That isolates the scheduling and storage change to the assignments rather than
the declaration order.

The default profile went from 5810 to 1800. Its remaining six differences were
double loads that the default assembler split into word loads. The linked
local judge and an independent app trial confirmed all 892 instructions and all
36 linked jump-table bytes under the alternate assembler. The app saved the
alternate profile for this function with the same flags. Adding
`-fno-strength-reduce` was unnecessary in the source comparisons. The related
switch-tail repair has its own made-up regressions. This address sequence and
the signed coordinate-copy allocation were verified on this one function.
