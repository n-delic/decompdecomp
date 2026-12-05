---
title: SN GCC reuses a physical-address call result for a command bias
kind: function
compiler: sn-n64-272-0001-as0004 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-05
---

An N64 packet builder stores a physical address relative to a
converted arena base, with a segment bias. The saved function scored
3225, and the archived alternate assembler baseline scored 215.

The exact source stages the arena conversion in a word local,
subtracts it from the packet address in place, then overwrites the
conversion local with the bias. The final sum reuses the same
carrier, yielding the target subtraction, immediate load and add.
The arena load and conversion each execute once in the original
branch. The transformations retain the same 32-bit address bits for
the physical address range. The app verified score 0 across 350
linked instructions under the alternate profile.

Trials coupling a branch-local bias assignment or a different
destructive destination scored 851 and 971. The exact carrier
depends on the lifetimes and address conversions at this site.
