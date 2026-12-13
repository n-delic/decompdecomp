---
title: SN GCC 2.7.2 changes vertex scheduling when a scoped store casts a halfword directly
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

An overlay vertex path normalized a texture coordinate by shifting an unsigned word left by 16, shifting the signed result right by 16, and returning a signed halfword. Casting the same coordinate to a signed halfword yields the same value with this compiler.

Writing the cast inside a single-statement `do { ... } while (0)` block at the S store improved two individual sites. At the second site the existing scope stayed in place and the cast store went in an inner scope. The surrounding Y, depth and T statements retained their source order.

The project judge saved 66,402 and then 66,367 from 66,416. The linked previews scored 66,236 → 66,222 → 66,187. All three builds emitted 11,789 instructions with a 0x190-byte frame. The second change resolved seven register-only mismatches. The function remains open.

[Scoping a normalized texture store](sn64-scope-normalized-vertex-texture-store.md)
