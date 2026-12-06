---
title: IDO 7.1 loads a float zero argument as addiu rd,$zero,0, an integer zero as move
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-06
---

What the function (or case) looked like and the exact compiler and flags:

Two small functions in an N64 game built as C++ (cfront-style virtual calls through `vtbl[i].f` with an `s16`
delta), profile above. Each passes a zero second argument that the target loads as `addiu $a1, $zero, 0` (the `li`
form, scheduled early), while every integer zero we wrote compiled to `move $a1, $zero` (`or`). One is a direct call
(`callee(arg0 + 0x80, 0)` after a first call passing an integer 0 that is `or`), the other a virtual call
`vtbl[0xA].f(this + 0x6C + vtbl[0xA].d, 0)` loaded before an `lh`. Both stuck at 200 (wrong-immediate charge).

The source change, and the measured result before and after (scores, the judge used):

The zero is a float: the callee takes `f32` and the call passes `0.0f`. A float after an integer argument travels in
an integer register, and IDO materialises its bits with `li`, which the assembler writes as `addiu`. Prototype
`s32 callee(void *, f32);` + `callee(p, 0.0f)` scored 0 in the app's judge for both (the virtual call with
`void (*f)(void *, f32)` in the vtable entry). The direct callee's matched C only forwards that argument, so its
`s32` type was never evidence. 64-bit constants (`0LL`, a `double` 0) also use the `li` form, but land in `$a2/$a3`.

Failed experiments that would otherwise be repeated:

`0`, `0u`, `(s32)0`, `(s16)0`, `(u8)0`, `(char)0`, `'\0'`, `(void *)0`, an enum constant, `1-1`, `0?1:0`,
`offsetof`-style `&((S *)0)->x`, a zero local, an unprototyped callee and `s8`/`s16`/`u8`/`u16`/`char` parameters:
all `move` (200). Saved bests at 10 and 15 dropped the argument and are wrong.

What is controlled evidence and what is one function:

Controlled: the same function judged with only the parameter type changed (`s32` 200, `f32` 0). Repair family
`call_arg_li_zero_float` (decomp-repair) proposes the rewrite for direct calls when the target has the `addiu`
form; indirect calls still need the function-pointer type changed by hand.
