---
title: Inline the terminal native vertex depth conversion
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-19
---

A native triangle captured an unsigned depth before packing its
colors. After the color stores, it negated and narrowed that depth
through a short local formerly used for a color. The local's last
read was the immediately following depth store.

Put the same cast and negation in the depth store. Keep the earlier
depth read and both color stores in place. The short color local
can retain its earlier role and no longer receives a depth value.

With SN GCC 2.7.2 `sn-n64-272-0001` and
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score fell from
22,958 to 22,858. The candidate emitted 11,854 instructions instead
of 11,855, removing the redundant halfword stack store. The frame
stayed at `0x190`. The aligned exact count fell from 10,535 to
10,527 as the linked branch comparisons changed.

The measurements come from one function. The existing proposal set
did not emit this candidate. The fixture checks the direct store
and rejects later reads of the reused local, an escaping address,
or a raw capture that has additional uses.
