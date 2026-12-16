---
title: Capturing the next projected vertex before color stores
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A renderer read the next transformed vertex pointer as it began writing that vertex. It could instead read the same pointer after storing the current texture coordinates and before storing the current packed colors. This part of the draw wrote through a separate output cursor and did not update the input pointer. The following copies of x, y and z read through the captured pointer.

Under SN64 GCC 2.7.2 as0001 with `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the isolated linked judge improved from 42,853 to 42,548. Both candidates emitted 11,828 instructions with a `0x1D8` frame. Four more rows aligned in the affected region, including the next y load and the output cursor store. An independent compile reproduced the score and diff rows.

Capturing the preceding vertex at the same point left the score unchanged. Scoping the winning pointer around just the two vertices produced the same judged rows as scoping it around the full four-vertex emission. These measurements are from one renderer.
