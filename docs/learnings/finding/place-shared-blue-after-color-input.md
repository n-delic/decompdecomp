---
title: Placing a shared blue halfword after a packed color input
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A renderer shared a signed halfword between native blue and projected
texture uses. Moving its uninitialized declaration after a later
packed RGB565 input changed the compiler's stack allocation. The
initialization, control flow, and all value uses stayed in place.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score improved
from 39,107 to 39,080. The shared halfword's slot moved from 0x136 to
0x146, and accesses to a separate word slot recovered the target
offset 0x13c. The frame stayed at 0x1d8 and the instruction count
stayed at 11,830.
