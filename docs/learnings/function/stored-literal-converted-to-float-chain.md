---
title: a constant stored to two words and converted to float is one chain (KMC GCC 2.7.2 -O2 -g)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

A 19-instruction N64 viewport reset: `addiu $v0, 1; mtc1 $v0; cvt.d.w; cvt.s.d`, then `sw $v0` to two words and
`swc1` of the converted value. m2c wrote two stores of `1` and `f = (f32) (f64) 1;`, which folds to a float constant.

The source was `f = (f64) (b = a = 1);` (`a` stored first), with `a` and `b` words. Exact under `-O2 -g`, as the
neighbouring functions are built. The m2c draft scored 1565 under that profile, the chain alone 315 (one global was
declared `s8`), and the chain with that global as `s32` 0. A local `i = 1` stored twice and converted is also exact.

Failed: the chain under `-O2` without `-g` scored 160 to 200, under `-O1 -g` 240. The library stalled at 365.
The rule is decomp-repair `stored_literal_converted_chain`. One function.
