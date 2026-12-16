---
title: Decoding projected green into its clamp halfword
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected quad decoded RGB565 green into one unsigned halfword and copied it to a signed halfword. The scale calculation continued to read the first local. Both locals represented the same value until the clamp wrote the second.

Decoding directly into the clamp halfword and using it as the scale input lowered the full-function link-and-compare score from 48,611 to 48,348 with SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`. The initial green store and final green reload now use the target registers at `0xBE`. The frame remained `0x1D8`, and the candidate emitted 11,821 instructions compared with 11,820 before. Aligned instructions with branch destinations normalized increased from 9,934 to 9,935.

The raw decode fits in both types because the mask and shift bound it to 0–252. The first local has no later read of that decoded value. Keeping only the direct decode gave the same score as also copying the result back into the dead local.
