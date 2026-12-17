---
title: Gathering an inline overlay blue decode
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected overlay captured an RGB565 word, decoded red and green, and
expanded blue before writing the packed blue and alpha halfword. Computing
the blue value beside red and green preserved the same input bits and the
same output store. It shortened the lifetime of the captured RGB565 word.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, this reduced the independently
linked score from 37,392 to 37,327 in one N64 draw function, with a 0x1a8
stack frame.
