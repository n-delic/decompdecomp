---
title: Store captured native T before the red and green pack
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A native quad wrote its third vertex's S, calculated and wrote
red and green, then wrote T. Moving the ordinary T assignment
immediately after S placed its halfword store at the target
instruction position, while preserving the packed colors and
the deferred depth write.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
full linked comparison measured 29,043 before and 28,848 after.
The candidate store still used a different source register.
The move left the candidate instruction count and the exact
aligned row count unchanged.
