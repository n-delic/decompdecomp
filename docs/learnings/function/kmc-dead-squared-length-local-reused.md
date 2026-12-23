---
title: a later squared length goes back into the earlier one's dead local (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A segment-against-sphere test of 107 instructions, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g` (the profile of its
matched neighbours; 1330 under the project default). It keeps a squared length in `c` early on and tests another one near
the end.

Source change, judged by the app: `if ((t0 * t0 + t1 * t1 + t2 * t2) < R)` to `c = t0 * t0 + t1 * t1 + t2 * t2;` then
`if (c < R)`, where `c` is not read again. 10 to 0. The two rows were the last `add.s` writing `c`'s register instead of
a temporary's, and the compare reading it.

The library's `dead_square_sum_local_reuse` rule writes this child. `prove_chain.py --families all` from the 10 did not
find it in the first 400 of 833 children.

One function, one observation; nothing else was tried.
