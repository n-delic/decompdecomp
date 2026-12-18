---
title: Three overlay coordinate carriers
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

An N64 renderer reads texture bytes 0, 1, and 3 for the first overlay
vertex’s S and T coordinates and the second vertex’s T coordinate. It
scales each byte by 16. The first S carrier is reused later for the fourth
vertex’s T coordinate after a separate assignment.

Rotating the three assignments and their corresponding first reads lowered
the linked score from 28,115 to 28,085. All three scaling instructions and
all three coordinate stores gained the target registers. The linked rows
elsewhere, the 0x198-byte frame, and the 11,843 emitted instructions stayed
the same. The measured profile was
`-G0 -mips3 -O2 -mgas -meb -mhard-float`.

Moving only the first T coordinate into a reused carrier increased the
score. The `rotate_overlay_first_st_second_t` repair preserves the later
assignment and read of the first S carrier. Synthetic tests check the
complete cycle and reject a carrier that still has a live read or escapes
before the later assignment. This is a linked observation on one function.
