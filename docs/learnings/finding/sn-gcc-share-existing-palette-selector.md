---
title: Reuse a palette bucket selector in a separate switch arm
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

In a large renderer, several switch arms already share a signed
halfword for the palette bucket index. Another arm initialized a
separate halfword before applying the same conditional palette
bias and indexing the same bucket table through a byte offset.

Reuse the existing halfword in that arm when every path to a use
passes through its initialization, and all other uses belong to
separate arms of the same switch. In the observed build, the
isolated linked score improved from 57622 to 57442 and eight
additional rows aligned exactly. Both builds emitted 11805
instructions and used the same 0x1c8-byte frame.
