---
title: Exchange native RGB565 red and blue halfword carriers
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A native quad decoded red, green, and blue from the same RGB565 word.
Its function-scoped unsigned red and signed blue halfwords also served
other drawing branches. Within this arm, exchanging the carriers at
both their writes and their packed high-byte reads preserved all values.
Each extraction produces 0 through 248.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
the full linked score fell from 28,656 to 28,646. The blue extraction
and the shift for its packed output moved from `$t6` to the target's
`$fp`. The red register also changed. The linked instruction count
stayed at 11,843, with two more exact rows.

Delaying only the red extraction until after the other native color
decodes scored 29,751 on the same starting source. The exchange was
verified for one independent draw arm.
