---
title: Commuting a palette sum after separating the depth local
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

In a native renderer, the unsigned palette nibble and halfword
lookup were added before a signed halfword conversion. Reversing
the sum originally tied the destination to the nibble register.
After separating a disjoint mesh-header pointer and face-depth
local, the reversed sum kept the target destination and placed
both inputs in the expected order.

With the sn-n64-272-0001 compiler and flags
-G0 -mips3 -O2 -mgas -meb -mhard-float, the active candidate
improved from 30,453 to 30,448, keeping its 0x198 frame. A separate
candidate with the target's 0x190 frame matched its first 464
instructions after both edits. It had matched 387 before them.
The existing commuted_base_add_scope_peel repair emitted the
verified active candidate.
