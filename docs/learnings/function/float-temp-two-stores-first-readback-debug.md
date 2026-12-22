---
title: A float temporary stored into two members is the expression at the first store, read back (KMC GCC 2.7.2 -g)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

A sound-object update of a 138-instruction N64 function. m2c's draft held `t = F(p, 0xC) - -1.28f;` over a byte
increment and a float store, then wrote `t` into two f32 members.

`-g` alone: 900 (the function's own `-O2` profile) -> 120; only the float load's place differed. Writing
`F(p, 0x10) = F(p, 0xC) - -1.28f; F(q, 0x28) = F(p, 0x10);` in the temporary's place: 0 (app judge).
The same edit under `-O2` without `-g`: 790.

Failed: moving only the increment above the `t =` line (60); reusing the byte temporary for the increment (120);
`prove_chain.py --families all` under `-g` (first 400 of 1189 children, none better than 120).

One function. The rule `float_temp_two_stores_first_readback` (decomp-repair) makes the edit.
