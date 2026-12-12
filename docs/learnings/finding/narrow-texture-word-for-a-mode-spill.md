---
title: Narrow a texture word to recover the mode spill slot
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: swap_measured_mixed_width_spills, vertex_texture_scalar_stores
date: 2026-12-12
---

In one N64 renderer, the target saved its draw mode at stack offset
0x11c. SN GCC put the candidate's mode at 0x8c and used 0x11c for a
scaled texture coordinate. Candidate stores at the latter offset all
followed a shift by four. Every source assignment to that coordinate
scaled an unsigned byte by 16, and every read supplied a texture
halfword.

Declare the coordinate as `u16` and exchange its declaration with the
mode declaration. The coordinate's values fit in the narrower type.
In the linked output, all ten mode stores and 25 aligned loads used
0x11c. One further load used 0x11c earlier than in the target.

The declaration change alone moved the private renderer's score from
75,706 to 75,708. Leaving the third vertex's S store in scalar form
and restoring the adjacent T store to its member form reduced the
score to 75,523. The same T store change in two other quad paths
reached 75,329 and 75,275. The candidate still compiled to 11,779
instructions with a 0x190-byte frame.
