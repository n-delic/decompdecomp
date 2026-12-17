---
title: Capturing the following screen vertex between overlay color stores
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

An overlay writes the second vertex's red-green and blue-alpha
halfwords before starting the third vertex. Capturing the third
vertex's screen pointer between the two color stores let all three
following coordinate reads use that pointer.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
full linked comparison measured 29,535 before the change and 29,450
after it. The only emitted change was that the halfword reload from
stack offset 0x166 moved after the two instructions loading the screen
pointer. The reload still used S5 where the target uses T9. The number
of exact aligned instructions, the 0x198 frame, and the 11,841 emitted
instructions were unchanged. Combining the pointer capture with the
staged blue shift tied the original score on this path.
