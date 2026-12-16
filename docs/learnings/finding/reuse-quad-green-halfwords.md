---
title: Reusing signed halfwords for overlapping green components
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A native quad renderer decodes two green components from distinct RGB565 words before it writes either vertex. Two function-scope signed halfwords hold the components. A third signed halfword carries a texture coordinate in other switch arms and has no references in this arm.

Assigning the earlier green value to the unused halfword and the later green value to the earlier value's previous halfword lowered the full-function link-and-compare score from 49,642 to 49,636. The compiler was SN64 GCC 2.7.2 as0001 with `-G0 -mips3 -O2 -mgas -meb -mhard-float`. Both candidates used a `0x1E0` frame and contained 11,819 instructions. The later green store and reload gained the target's stack offset.

Moving the earlier green value alone tied the parent score. Moving both values together exposes a separate binding for each component during their overlapping live ranges. The Rust fixture covers both stores and rejects extra uses, escaping addresses and jumps into the edited arm. The linked result is an observation on one renderer.
