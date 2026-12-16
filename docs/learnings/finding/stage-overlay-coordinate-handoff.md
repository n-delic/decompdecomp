---
title: Reusing an earlier coordinate binding for an overlay's last vertex
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

Three projected overlay arms each capture texture bytes into halfword coordinates. An earlier vertex consumes its coordinate before the last vertex writes T. Copying the final T value into the earlier binding immediately before the last store changes the compiler's register allocation.

Applying the handoff in all three arms lowered the linked score from 43,819 to 43,784 with SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`. With branch destinations normalized, 9,966 instructions aligned, up from 9,959. Several earlier coordinate shifts and stores moved from `$t4` to the target's `$t5`. Both builds used a `0x1D8` frame.

The last coordinate comes from an unsigned byte scaled by 16. Its largest value is 4,080, which fits the signed halfword. The rewrite proves the earlier binding is dead at the insertion point and leaves the original byte read at its original location.
