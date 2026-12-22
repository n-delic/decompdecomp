---
title: A stepped cursor read at the wrong subscripts, and a two-arm bounds routine under -g
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-22
---

A 79-instruction leaf: for fewer than 4 points it writes a box of +-radius*0.70710677 around the origin, else it
takes the min and max of the points (12 bytes each, starting at +0x14 of the record). KMC GCC 2.7.2
`-G0 -mips3 -mgp32 -mfp32 -O2 -g`, like its matched neighbours; the function's profile was plain `-O2`.

The source change and measured result (app judge and `fast_judge.py`):

- The saved best (1070 under either profile) stepped an `f32 *p` and read `p[5]`, `p[1]`, `p[2]`. The target's three
  loads are at 0x14, 0x18 and 0x1c, so the last two are `p[6]`, `p[7]`: two operand-only rows.
- Exact from a plain typed rewrite: a record `{ V3 center; f32 radius; u32 count; V3 points[1]; }`, `n` local, a `for`
  over `points[i]`, each coordinate read once into `v` (otherwise the store to the minimum makes GCC load it again),
  chained `x = y = z` stores, and in the small arm both products in locals before either chain (325 -> 0; written
  inside the chains, the second product comes after the first chain's stores).
- From the old best under `-g`: `guard_counter_compare` 550, `explicit_loop_backedge` 300, then the two subscripts
  (150 each, 0 together). No library family offers the subscript change (queued on the repair list).

`addiu $sp, $sp, -8` in this leaf comes with the `-g` source as written; no padding array is needed.

What is controlled evidence and what is one function: all of it is one function.
