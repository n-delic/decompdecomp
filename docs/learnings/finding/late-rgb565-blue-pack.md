---
title: Delaying RGB565 blue packing until the vertex store
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

An overlay vertex decoded the blue component from a packed RGB565 word and kept it in the upper byte of a halfword until publishing the vertex. Keeping the decoded component in a signed halfword and staging the high-byte shifts in a local at the final store let the compiler match the target's register order for the blue and alpha addition. The decoded value stays in the range 0 to 248, so packing it later yields the same halfword.

With SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the isolated linked score improved from 41,961 to 41,911, with the same `0x1D8` frame. Putting the shifts directly in the addition scored 42,322, or 42,312 with the operands reversed. An independent compile reproduced 41,911 and every diff row. These measurements cover one renderer.
