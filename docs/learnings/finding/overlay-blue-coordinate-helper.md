---
title: Exchanging overlay blue and texture through an inline color helper
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

An overlay writer kept a decoded RGB565 blue component and the next vertex's texture coordinate in separate halfword locals. Each value fit either local. Exchanging the bindings within the overlay kept both computations and stores in place. The inline color helper received the blue from a spill, and the following vertex's texture store used the target register.

With SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the isolated linked score changed from 41,911 to 41,317 with the same `0x1D8` frame. The original-frame candidate improved from 45,327 to 45,007. Exchanging the second green component and the fourth texture coordinate alone scored 42,289 on the overall candidate and grew its frame by eight bytes. The original-frame candidate's combined exchange likewise grew its frame by eight bytes. An independent compile reproduced 41,317 and every diff row. These measurements cover one renderer.
