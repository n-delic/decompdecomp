---
title: Scheduling a pair of projected texture byte reads together
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

Two draw arms read the same eight texture bytes and multiply each value
by 16 into a separate local. Moving byte 2 immediately before byte 4 at
both sites made both byte 2 loads match the target. The destinations and
texture uses stayed the same. Byte 3 still appeared in a different place
in the instruction stream.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the independently linked
score moved from 35,883 to 35,863 with the same 0x1a8 stack frame. Applying
the same source change to a third arm that used different destinations
raised the score to 35,993.

The `schedule_paired_base_uv_reads` repair recognizes two identical runs
of eight ordinary byte reads with distinct, unescaped scalar destinations.
It keeps each byte's destination and moves the same pair of reads in
both runs.
