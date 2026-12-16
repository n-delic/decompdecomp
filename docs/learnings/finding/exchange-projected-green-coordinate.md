---
title: Exchanging a projected green channel and a texture coordinate
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected quad keeps the third vertex's green channel alive across the decode of its S texture coordinate. The green uses an unsigned halfword and the coordinate uses a signed halfword. The two locals have overlapping lifetimes, so using the same local for both would overwrite the green before the renderer packs it.

Exchanging the two halfword bindings lowered the full-function link-and-compare score from 49,136 to 48,899 with SN64 GCC 2.7.2 as0001 and `-G0 -mips3 -O2 -mgas -meb -mhard-float`. Two clamp stores to the target's `0xBE` slot became byte-identical. Three later fourth-vertex color stores also gained the target registers. The frame grew from `0x1D8` to `0x1E0`, and the instruction count changed from 11,819 to 11,820. With branch destinations normalized, the comparison aligned 9,931 instructions, up from 9,926.

A byte times 16 fits either halfword. The green decode is at most 252, and a signed halfword scale divided by 4096 after multiplication keeps it within the signed halfword too. The packed color expression converts the green back to its original unsigned interpretation.
