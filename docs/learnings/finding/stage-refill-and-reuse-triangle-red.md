---
title: stage refill and reuse triangle red
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-18
---

A native N64 renderer reset a packet bucket to 16 entries and then
advanced the reserve cursor. In the immediately following triangle draw,
a branch-local unsigned halfword carried the first RGB565 red component.
The ROM used one register for the refill count and updated reserve
address.

The revised source stages both refill values in one unsigned 32-bit
local, then gives the triangle's first red component the function-scope
halfword already used for red in the preceding draw. The refill change
alone raised the linked score from 24,866 to 25,207. Combining both changes
lowered the score to 24,128. There were 69 additional exact comparison
rows and 65 fewer reciprocal S5/T9 register substitutions. The frame
stayed at 0x190 and the emitted instruction count rose from 11,847 to
11,850. An independent link reproduced every comparison row.

The search also tried exchanging the first red with the second texture T.
That exchange raised the linked score substantially. The measured results
are observations from one function. The repair's fixtures cover the target
refill register, the pointer ABI and the red carrier's live-out uses.
