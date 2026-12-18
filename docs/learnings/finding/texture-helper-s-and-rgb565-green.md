---
title: Texture helper S and RGB565 green
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

An N64 renderer decodes the second native vertex's S coordinate and green
channel into separate signed halfwords. S is the high byte of a texture word
multiplied by 16. Green comes from the masked RGB565 word. The S value is
passed by value to a static inline helper with pointer arguments for the
texture destinations. Green is read later by the packed red and green store.

Exchanging the two complete local assignments and their reads in one switch
arm lowered the linked judge score from 28,160 to 28,155. Both values fit in
either halfword. The texture S store uses the target register after the
exchange. The 0x198-byte frame and the 11,843 generated instructions were
unchanged. Five other aligned operands also changed but still differed from
the target.

The measured profile was `-G0 -mips3 -O2 -mgas -meb -mhard-float`. Giving
the T coordinate its own local had raised the score in earlier trials. Using
the texture helper for eight other groups of adjacent stores tied and one
regressed. The exchange is an observation on this function, with synthetic
tests for the helper definition, operand position and macro shadowing.
