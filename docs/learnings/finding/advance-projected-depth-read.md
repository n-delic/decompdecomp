---
title: Reading captured vertex depth before the texture stores
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected overlay used a captured screen vertex pointer for x, y and z. Reading its depth immediately after y shortened the gap between the two screen-coordinate reads. The renderer still wrote the depth to the output at its original point, after the intervening signed texture stores and red-green output.

With SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the isolated linked score moved from 42,448 to 42,257. Both candidates emitted 11,828 instructions with a `0x1D8` frame. The y halfword store aligned, and the following input-depth load aligned with a register difference. The independent compile reproduced the score and diff rows.

Deferring negation of the previous vertex depth through its existing signed halfword left the score unchanged. Using a new unsigned local for that previous depth worsened the score to 42,743. These are measurements from one renderer.
