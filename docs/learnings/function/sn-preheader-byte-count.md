---
title: SN GCC groups a preheader byte count with the base copy
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 update reloads a global record base, copies it for the loop body
and reads a byte count for the entry guard. The target keeps the
original base register for the count load and uses the copied base for
the body's mode byte. The latch reloads the base again and assigns the
body pointer only when continuing.

The linked score moved from 320 through 235, 145 and 85 as the source
spelled the reload edges separately and staged existing address
arithmetic in unsigned O32 words. Giving the second single-record
update its own incoming value and destination locals reached 5.

The final change put the byte count load and private base assignment
in one GNU statement expression yielding the count. The app verified
0 under the same profile. Moving only the count load before the base
copy scored 115. Keeping the original equivalent parity arms and
grouping the load with the copy scored 0, and removing those arms
from the exact source also scored 0. The Rust repair emits the grouped
form when the target shows the same global reload and both byte uses.
Its generated source exactly matched the independently replayed C.
