---
title: Applying the native RGB565 blue mask before scaling
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A native draw decoded the five RGB565 blue bits as a shifted word masked
with 0xF8. Masking the original word with 0x1F and multiplying by eight
produced the same value. It changed the schedule around the blue spill
and the following vertex color reads.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the independently linked score
improved from 36,686 to 36,476 in one N64 draw function. The stack frame
stayed at 0x1a8.
