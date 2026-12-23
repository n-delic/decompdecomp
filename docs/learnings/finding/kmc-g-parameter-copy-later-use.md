---
title: under KMC GCC 2.7.2 -g, a later use of a copied parameter keeps it in a saved register of its own
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 231-instruction N64 update function (two float conversion loops over a u16 table) with `T *obj = arg0;` at the top and
the final call still passing `arg0`.

Passing `obj` at that call: 603 -> 0. With `arg0` there, ours had an extra `move $s3,$s1`, one more saved register and a
frame 8 bytes larger. Separately, the callee-filled two-float buffer declared `f32 [16]` rather than `[2]` was 10 stack
rows from exact. Without `-g` the same C judged 2481, so try `-g` before reading the diff.

`prove_chain.py --families all` (400 variants) reached neither edit. decomp-repair rules `parameter_copy_later_use` and
`float_pair_buffer_extent` make them.

Evidence is one function.
