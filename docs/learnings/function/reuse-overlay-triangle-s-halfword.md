---
title: Reuse a shared halfword for overlay triangle S
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-19
---

A projected triangle decoded its third overlay S coordinate into
a case-local signed halfword. The source byte is unsigned and the
scale is 16, so its range is 0 through 4080. The value also fits
in an unsigned halfword already used for overlay S in another arm.
Remove the case-local declaration and use the shared halfword at the
decode and direct store. Its earlier lifetimes in the switch are
independent of the selected overlay.

With SN GCC 2.7.2 `sn-n64-272-0001` and
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, the original linked score
fell from 22,838 to 22,828. Both the decode and the store now use T8.
Those two rows became exact. The 0x190 stack frame and the 11,854
emitted instructions stayed the same.

The previous registry proposed 1,081 candidate sources for this
baseline and did not reproduce the edit. The relevant eight modules
proposed four distinct sources before the shared halfword rule.
