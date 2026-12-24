---
title: A const local pointer for float field reads moves register allocation (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: controlled
date: 2026-12-24
---

A 150-instruction N64 matrix builder (sine-table lookups, a rotation matrix and its transpose, a translation read
from a three-float record) built with `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`.

Source change: `Vec3 *pos = arg4;` to `const Vec3 *pos = arg4;`. Score 1855 -> 145 (app judge profile, fast_judge).
Then the three loads in field order (`vx`, `vy`, `vz`) gave 0.

Failed experiments: statement and declaration order hill climbs, flipping the chained assignments, operand swaps and
dropping the `sysz`/`sycz` temporaries all stayed at 1845 or worse without `const`.

Controlled: one function, one-word change. The repair is decomp-repair's `const_read_local_pointer`.
