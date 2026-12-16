---
title: Rotating three overlay color bindings
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected overlay decodes three color values into unsigned halfwords and reads each once when packing vertex color. The first and last values hold green components. The middle value holds blue.

Rotating which binding carries each value lowered the linked score from 44,018 to 43,875 with SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`. The compiler emitted 11,827 instructions in a `0x1D8` frame in both builds. Three instructions newly aligned after normalizing branch destinations. One halfword store moved from `0x1A6` to `0x9E`. Another store and its reload moved from `0x9E` to `0xCE`.

The rotation preserves every decoded value and keeps the assignment and read at their original points. The compiler chooses different stack slots for the bindings. The rewrite proves that each binding is independent of the other switch arms and carries its overlay value only within the selected region.
