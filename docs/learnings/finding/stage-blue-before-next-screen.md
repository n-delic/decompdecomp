---
title: Staging blue before loading the next screen vertex
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

In a projected quadrilateral overlay, writing the red-green halfword
first and staging the blue left shift before capturing the next screen
pointer changed the position of the blue halfword reload. The signed
right shift and alpha addition remained in the blue-alpha store.
Capturing the pointer after the red-green store by itself tied the
original score.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
independent linking measured 29,594 before and 29,535 after. The reload
moved to the correct instruction position and destination T9, with
stack offset 0x146 still differing from the target's 0x166. The frame
stayed at 0x198 and the candidate emitted 11,841 instructions in both
cases.
