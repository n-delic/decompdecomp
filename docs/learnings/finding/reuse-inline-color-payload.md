---
title: Reusing an inline helper for adjacent color stores
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected overlay stored red-green and blue-alpha into adjacent halfword fields. A native draw path already used an inline helper that computed the same packed values and wrote through pointers to those fields. The overlay could call it with the two field addresses and its existing color values.

Under SN64 GCC 2.7.2 as0001 with `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the isolated linked score moved from 42,468 to 42,448. Both candidates had 11,828 instructions and a `0x1D8` frame. Four register rows aligned, including the alpha byte load, the right shift, the addition and the blue-alpha store. An independent compile reproduced the score and rows.

The same rewrite in a different projected arm worsened the score to 43,268. Reusing the helper in the successful arm also improved a separate `0x1A8` frame candidate from 42,619 to 42,599. The measurements come from one renderer.
