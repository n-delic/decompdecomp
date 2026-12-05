---
title: Keep draw-loop values in their roles and use the symbolic table address
kind: function
compiler: SN GCC 2.7.2 as0004
evidence: verified
date: 2026-12-05
---

An N64 draw routine adjusted a wrapped index in one loop, then drew with a fixed horizontal coordinate in another. Its saved score was 625 under `sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float`. An archived trial under `sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float` scored 25. The latter was applied when the linked result reached 0.

A pointer-sum cast through a 32-bit integer reduced the alternate-profile result to 20. A scratch ternary and shared call-result local reached 15, but moved the result from `s1` to `s3`. Keeping the signed call result direct and the ternary reached 55, with the fixed coordinate and draw cursor exchanged. Two nested one-shot scopes around the existing fixed-coordinate initialization and final draw call restored their register roles and scored 5.

Replacing the numeric dispatch-table address with the corresponding symbolic address produced the linked exact result. The address and table index were unchanged at runtime. The preceding scratch and scope choices are recorded for this case. The reason for their combined allocation effect remains a hypothesis.
