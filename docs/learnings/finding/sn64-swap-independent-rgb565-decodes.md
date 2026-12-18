---
title: Swapping two independent RGB565 decodes
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A projected quad overlay captured both RGB565 input words before it
extracted the channels. Computing all three components of the second word
before all three components of the first word changed the generated
instruction order. The input reads, channel expressions, and output stores
kept their source order.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the independently linked and
recorded score improved from 26,752 to 26,651. Both candidates retained the
0x198 stack frame. Eleven target rows became exact and one previously exact
row changed. A partial interleave that moved the second red and green ahead
of the first pair while leaving the blue calculations interleaved scored
26,806 on the same source.

The `interleave_paired_rgb565_decodes` repair offers both orders for
distinct, non-escaping scalar inputs and outputs. The full swap keeps the
red, green, and blue writes together within each decode.
