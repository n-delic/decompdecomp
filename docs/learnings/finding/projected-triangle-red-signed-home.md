---
title: Sharing the triangle red and texture bindings across frame layouts
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected triangle kept the first red component in a 32-bit local and
a later texture coordinate in a signed halfword local. Exchanging the
bindings moved the red quotient and its saturation value into two
target stores at the same stack offset. The packed red expression
explicitly retains the lower 16 bits.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the independently linked
score moved from 35,596 to 35,269 in the 0x198 frame. The same exchange
in the 0x1a8 frame moved 35,430 to 35,803. Applying it to the related
quad also regressed. The existing
`exchange_triangle_red_and_texture_halfwords` repair compiled to the
same linked rows as the manually tested exchange.

The compact candidate used an earlier overlay exchange that shared two
unsigned halfword locals for a bounded blue component and a scaled
texture byte. The texture store kept its explicit signed cast. That
exchange moved the linked score from 35,735 to 35,671 before the two
texture read schedules. The `exchange_overlay_blue_coordinate` repair
now recognizes the unsigned locals with that signed store.
