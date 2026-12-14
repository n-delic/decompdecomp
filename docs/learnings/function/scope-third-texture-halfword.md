---
title: Keeping a projected triangle's third T coordinate in a case-local halfword
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

Two projected triangle cases in an N64 renderer stored the third T
coordinate through a signed-word local shared with native faces. Giving
each projected case its own signed-halfword local reduced the live byte
score from 60,469 to 60,449 with
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`. Each case
loads an unsigned byte and multiplies it by 16, so the largest stored
coordinate is 4,080. The load and store stay in their original order.

Scoping either case alone scored 60,459 in the scratch judge. The native
face paths still assign and read the original shared local.
