---
title: KMC GCC 2.7.2 -g, m2c's nested guards around the whole body are flat early returns
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 148-instruction N64 sphere-against-triangle test (gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g), an `int`
function whose draft nests the whole body three deep, `if (!(a)) { .. if (t != 0xFF) { .. if (!(b)) { .. } } } return 0;`.

The source change: each level written as `if (c) { return 0; }` with the rest after it, and the plane distance read
through `*(T *)(p + K)` directly, not through two `f32` temporaries. Judged by the app's judge: 1160 for the nested
form; guards alone 100; guards with the temporaries inlined 0 (the app recorded the match).

Each of the first two levels alone leaves the score unchanged, so a greedy chain stops before the third. The library
steps are `guard_tail_return_hoist` three times, then `embedded_assign_first_use`.

Failed: the guards one or two at a time (no change); returning the last test as `-(x != 0) & 3` or as two returns
gives the same code here.

Without `-g` a plain typed rewrite scored 380; with `-g` it was 0. One function, so no claim about other shapes.
