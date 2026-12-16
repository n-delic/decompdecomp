---
title: exchange native green with an earlier S member store
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-16
---

A native rendering arm decoded a texture S coordinate from the
high byte of an unsigned halfword, multiplied by sixteen. It
decoded RGB565 green later. In this case the texture store was
through the named S member, before the packed red and green store
for the next vertex.

Exchanging the two signed halfword carriers preserved both store
operands. The linked score fell from 51,764 to 51,626 with the same
0x1C8 stack frame, and the application recorded the result.

The repair requires the bounded texture decode and distinguishes
the S member store from T and from the scalar store at offset
eight. The linked result was observed on one renderer.
