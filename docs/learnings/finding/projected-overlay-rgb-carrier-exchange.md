---
title: Exchanging two RGB565 carriers across projected overlay draws
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

Three projected quad overlay paths in an N64 renderer decode RGB565
components into function-scope halfwords before packing red and green into
each output vertex. In each overlay, the third vertex's red component and
the fourth vertex's green component are assigned once and consumed once.

Exchanging those two bindings at both the captures and the packed stores in
all three overlays improved the linked comparison score from 56,596 to
56,301. The source retains both field values, the decode order, and the
output store order. The frame stayed at 0x1c8 and the compiler emitted
11,809 instructions, up from 11,806.

Swapping the first vertex's green and blue bindings across the three overlays
tied at 56,596. Exchanging the third red and fourth red bindings regressed
to 63,133. The score changes reflect one function compiled with the flags
above. Controlled tests cover the rewrite's initialization and liveness
conditions.
