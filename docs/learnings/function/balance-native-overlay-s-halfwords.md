---
title: Balance shared texture halfwords across draw paths
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-19
---

A native quad and a projected triangle share two unsigned halfwords.
The native quad keeps a pair of S coordinates live at the same time,
writing one directly and passing the other to an inline vertex writer.
The projected triangle overlay publishes its third S after its base
draw has finished using those halfwords.

Exchange the two native S captures and their consumers, and retarget
the overlay's third S capture and direct store to the other halfword.
The compiler allocates the two shared halfwords across the whole
function. The native exchange by itself changed the scratch register
allocation and increased the linked score.

With SN GCC 2.7.2 (sn-n64-272-0001) and
-G0 -mips3 -O2 -mgas -meb -mhard-float, the combined edit lowered
the original linked score from 22,818 to 22,798 and made four more
comparison rows exact overall. The 0x190 stack frame and the 11,854
emitted instructions stayed the same. Seven existing modules proposed
eight candidates from the starting source without this combined edit.
