---
title: Shared inline helper for native texture halfwords
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A large N64 renderer writes the second vertex's signed texture coordinates in two
triangle switch arms. Each arm stores a different S value and uses the same
local for T. The period compiler profile was
`-G0 -mips3 -O2 -mgas -meb -mhard-float`.

Two adjacent member assignments became a call to one static inline helper in
each arm. The helper takes pointers to the two output fields and the two
signed halfwords by value. It writes S followed by T. The original local depth
capture and subsequent color and depth assignments retain their source order.

The linked judge score fell from 28,420 to 28,160. Both sources emitted 11,843
instructions. Exact aligned rows increased from 10,275 to 10,281, and the
stack frame stayed at 0x198 bytes. The helper recovered the ordering of the
second vertex's packed red and green store relative to the third screen
pointer load in both arms. Register and spill differences remain.

Wrapping the two direct writes in a single `do { ... } while (0)` raised the
score to 49,706 or 49,791 for one arm and 69,319 for both. Giving the T value a
new per-arm local also raised the score. The paired helper result is a linked
observation on this function. Synthetic tests exercise recognition,
equivalent store order, and cases where the rewrite would be unsafe.
