---
title: Fusing the staged RGB565 green at its decode
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected triangle decoded RGB565 green into a word local and
copied it to a halfword after three independent neighboring color
decodes. The word value was dead after the copy. Decoding directly
into the halfword retained the mask, width and order of the packed
input reads.

With the sn-n64-272-0001 compiler and flags
-G0 -mips3 -O2 -mgas -meb -mhard-float, independent linking measured
30,753 before the change and 30,553 afterward. Both versions emitted
11,840 instructions and used a 0x198 frame. The shift used the
expected destination register and its following move issued earlier.
Fusing at the former copy location scored 52,061.
