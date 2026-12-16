---
title: Swapping two scalar writes in a mixed byte fallback
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A conditional fallback initialized two scalar bytes and two byte fields in local records to the same constant. Swapping the two adjacent scalar assignments in one branch restored an aligned register operand. The assignments write distinct, nonvolatile locals and their right-hand sides are literals.

The linked score moved from 43,784 to 43,779 with SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`. With branch destinations normalized, 9,967 instructions aligned, up from 9,966. Both candidates emitted 11,826 instructions and used a `0x1D8` frame. An independent linked build reproduced the winning score and all alignment rows.

Moving the third byte to the start of a different arm yielded 127,998 and enlarged the frame to `0x200`. Moving it to the end of that arm retained the frame and scored 43,844. The result was specific to the placement and branch tested.
