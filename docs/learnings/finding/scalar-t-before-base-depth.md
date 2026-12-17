---
title: Writing base texture T before color and deferred depth
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A base draw captured the projected depth, wrote texture S and T, and then
published color and depth. Writing texture T through the signed halfword
at byte offset 10 preserved the same value and store order in C. The
compiler changed the instruction schedule around the vertex writes.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the independently linked score
improved from 36,950 to 36,716 in one N64 draw function. The stack frame
stayed at 0x1a8.
