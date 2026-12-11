---
title: Existing texture-coordinate copies change a close SN64 register allocation
kind: function
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-11
---

A 391-instruction N64 display-list builder processed a texture's page,
palette, and four vertex coordinates per iteration. The saved source scored
405 under the current KMC profile. Under the SN64 profile above it scored 35,
with seven rows swapping the palette index and scaled V endpoint between
`$t6` and `$t7`.

Once the raw coordinates had supplied both endpoints, the page, and the
scaled origin, move the two existing copies of the scaled origin just
before the independent final V endpoint mask and shift. All memory reads,
stores, and call arguments retain their original C evaluation order. Two
isolated linked runs scored 0, and the app saved a fresh byte-identical
match with the SN64 settings for this function.

| Source change under the SN64 profile | Score |
| --- | ---: |
| Saved source | 35 |
| Move the two origin copies before the final V scaling | 0 |
| Move the V scaling past the first two color reads | 275 |
| Move the V scaling past the first color read only | 445 |
| Narrow the masked palette local to a byte | 235 |
| Use a signed halfword palette field or spell the flags load with an ordinary local | 35 |

The baseline allocation dump gives the palette four weighted references
over 117 live instructions and the scaled V six over 177. In the 275-point
control, the scaled V starts two scheduler instructions later and retains
the same last use. Its live length falls to 175 and the desired registers
are assigned. That control keeps the raw V sum live across the red and
green loads, causing the three color registers to rotate. The verified
copy placement keeps the raw V use ahead of those loads. The dump measures
the allocator change in the timing control. Its connection to the winning
source edit is an inference from the exact output.
