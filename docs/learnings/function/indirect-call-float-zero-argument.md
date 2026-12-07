---
title: indirect call float zero argument
kind: function
compiler: IDO 7.1 -O2 -mips2
evidence: observation
date: 2026-12-07
---

An N64 method call through a function-pointer field, written by m2c as `M2C_FIELD(obj, M2C_UNK (**)(void *, M2C_UNK), 0x54)(p, 0)`. IDO 7.1 -O2 -mips2 -G 0 loads that integer zero as `move $a1, $zero`; the target has `addiu $a1, $zero, 0`, the load of a float zero in an integer argument register.

Pointer type's second parameter `f32` and the argument `0.0f`: 200 -> 0 (fast_judge, the app's own judge). `call_arg_li_zero_float` only rewrote direct calls; it now rewrites the parameter list inside the pointer type at the call. The library's `indirect_call_argument_fit` alone dropped the argument (100, the row missing).

Only the type written at the call is changed, so a pointer typedef shared by other calls is unaffected.

One function, verified exact; the unit tests cover the shape.
