---
title: Reusing an idle halfword for projected quad red
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

The projected quad path used a local unsigned halfword for its second red
channel. The first draw decoded and scaled the channel, then the overlay
initialized it again from a packed color. Reusing an idle function-scope
unsigned halfword preserved both definitions, their reads and the packed
color stores.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the independently linked score
fell from 37,603 to 37,592 in one N64 draw function. The stack frame stayed
at 0x1a8. The same change tied the existing score of 37,604 on a related
candidate with a 0x1a0 frame.
