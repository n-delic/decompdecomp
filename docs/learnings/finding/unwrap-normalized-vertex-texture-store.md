---
title: Unwrapping a normalized vertex texture store
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

An overlay vertex sampled its depth and then assigned a normalized texture S
halfword inside a single-iteration loop. Removing the loop preserved the
helper call and the ordered texture, color and depth writes. The compiler
moved depth negation closer to its corresponding store.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, this lowered the independently
linked score from 37,592 to 37,492 in one N64 draw function. The stack frame
stayed at 0x1a8.
