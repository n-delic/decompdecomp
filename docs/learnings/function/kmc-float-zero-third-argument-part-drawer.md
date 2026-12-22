---
title: A float zero third argument after an integer one (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

A 31-instruction N64 part drawer: it builds a node on the stack, pushes it on the matrix stack, draws a part list
and pops. KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`, the profile its matched neighbours use.

The target stores a float zero to `0x10($sp)` and moves the same register into `$a2` (`mtc1 $zero, $f0; nop;
swc1 $f0, 0x10($sp); ...; mfc1 $a2, $f0; nop`). m2c's prototype had the third parameter as an integer
(`f(M2C_UNK *, s32, M2C_UNK, f32, f32)`), which gives `move $a2, $zero`: the parameter is `f32`.

Measured by the app's judge on m2c's draft: 720 under `-g` (880 without), 60 with the parameter typed `f32`, 0 once
the draft's `do { do { } while (0); } while (0);` is dropped (family `fence_strip`). Plain C written with the `f32`
parameter was 360 without `-g` and 0 with it.

Failed: without `-g` no version was exact (the `nop` after `mtc1` and the epilogue order differ).

Controlled: the decomp-repair rule `prototype_int_parameter_float_zero_mfc1` (extended to a third parameter after an
integer one) makes the retyped child from the draft. The rest is one function.
