---
title: Schedule both displaced texture byte pairs together
kind: function
compiler: N64 SN GCC 2.7.2 (sn-n64-272-0001)
evidence: observation
date: 2026-12-19
---

One projected quad reads eight unsigned texture bytes from the same
ordinary scratch pointer and scales each by 16 into a separate local.
The reads form a contiguous run with distinct destinations and no writes
to the scratch record.

Change the source order from `0, 1, 2, 4, 3, 6, 5, 7` to
`0, 1, 4, 2, 3, 5, 6, 7`. Each coordinate keeps its original offset,
destination, and scale. At this site, moving the two pairs together
restores the compiler's emitted byte loads from offsets 5 and 6,
while changing the schedule and register operands earlier in the run.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the original compiler
lowered the linked score from 22,462 to 22,312. The compiled instruction
count stayed at 11,854, and the linked diff gained one exact aligned row.
The prior Rust registry generated 1,081 proposals without this source.
