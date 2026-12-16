---
title: Green-first RGB565 extraction improves a native triangle decode
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-16
---

A native triangle decoder extracted red and then green from one captured RGB565 halfword. Both captures wrote different unsigned halfword locals. Moving the green assignment before the red assignment left the masks, shifts, source read, and subsequent blue capture in place.

The linked score improved from 50,852 to 50,837. Moving the preceding texture assignment across the red extraction tied the baseline. A broader reconstruction of the decode order scored 53,376.

The Rust `decode_rgb565_green_before_red` family offers the adjacent swap when the packed input and both destinations are distinct, non-escaping scalar values.
