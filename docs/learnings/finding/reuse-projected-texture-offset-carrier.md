---
title: Sharing the first projected texture coordinate across draw arms
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

Several draw arms scaled the first texture byte by 16 and passed it to a
signed halfword normalizer. A separate arm already used a wider local
for the same bounded coordinate. Sharing the wider local across all
three normalized paths preserved the input and output values. Sharing
it in only one arm changed the allocation much more and raised the score.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the independently linked score
improved from 36,716 to 36,706 in one N64 draw function. The frame stayed
at 0x1a8.
