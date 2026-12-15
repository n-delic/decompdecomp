---
title: reuse signed coordinate for native green
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A native triangle draw decodes RGB565 green into an unsigned
halfword and reads it for the low component of a packed color store.
Other switch arms use a signed halfword for a vertex's S coordinate.
The triangle arm has no existing uses of that coordinate local.

Reusing the signed halfword for the green assignment and its read
lowered the linked ROM score from 55,647 to 55,642 with the flags
above. The mask and shift bound green to 0 through 252. The signed
halfword represents every possible value and promotes to the same
integer in the addition.

The three larger carrier reassignments guided by the target stack
offsets scored 61,972, 59,522, and 60,051. The smaller change only
rebinds the two green references. Fourteen targeted proposals from
the prior registry did not reproduce it.

The score change is an observation on one function. Synthetic
coverage checks the signed carrier, including an existing by-value
coordinate helper call in another arm, and rejects overlap or a
missing initialization.
