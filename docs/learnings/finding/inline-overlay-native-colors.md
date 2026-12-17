---
title: Inlining the overlay color pair before deferred depth
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected overlay passed its packed red-green and blue-alpha stores
to an inline helper through two pointers into the same output vertex.
Writing the same two fields directly preserved their order and the
unsigned conversion of the signed red input. The following wrapped depth
store stayed in place.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the independently linked
score dropped from 35,859 to 35,739 in the same 0x198 frame. The compiler
moved both instructions that load the following screen pointer to the
target's positions.

The `inline_native_color_payload_before_staged_depth` repair checks
the helper body and the output field layout. It requires ordinary
unescaped inputs so the first store cannot change an input used by
the second store.
