---
title: A 64-bit division written as the helper call leaves the call value's $v0 free; written as `/` it does not
kind: finding
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
families: wide_division_libcall_operator
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 36-instruction timing routine in an N64 game (SN GCC 2.8.1, the flags above) stores
`((osGetTime() - last) << 6) / 3000` into a word, then calls a waiter with 0. The split named libgcc's `__udivdi3`
`func_800570C0` (`u64 f(u64, u64)`), and m2c wrote the call. The only remaining rows: the store's `lui` took `$v0`
where the target has `$a1` (`lui $a1, %hi(D); jal wait; sw $v1, %lo(D)($a1)`).

The source change, and the measured result before and after (scores, the judge used):

1. The u64 subtraction and the shift as separate statements on one local (`now = osGetTime(); now -= last; now <<= 6;`)
   instead of one expression: 340 -> 10 (fast_judge, confirmed by the app). One expression made the difference a
   short pseudo in `$v0` and added an `sll` out of the call's delay slot.
2. The call written as the operator, `D = ((osGetTime() - last) << 6) / 3000;`: 10 -> 0 (app: matched). With the
   call, cc1 copies the DImode call value and only its low word is read, so a `(use $v0)` ends `$v0`'s life right
   after the call and local-alloc gives the `%hi` pseudo `$v0`. As `/`, the libcall block keeps `$v0:$v1` live to the
   store, `$v0`, `$v1` and `$a0` (the next call's argument) are taken, and the `%hi` gets `$a1`. With the operator the
   one-expression form is exact too, so step 1 was only needed by the call form.

Failed experiments that would otherwise be repeated:

Every spelling of the call kept `$v0` (10): a `(u32)` cast, `& 0xFFFFFFFF`, `s64`/`s32` types, an unprototyped
waiter, a result local (u32 or u64; a u64 local also undid step 1: 340), `do { } while (0)` around the call or the
store (460-822), a struct view sharing the store's base with a later global (worse). The first scheduler always
launches the `%hi` late because its pseudo is set once (`7f000001` priority in the `-dS` dump).

What is controlled evidence and what is one function:

One function. The rule to keep: a call to a helper with `u64 f(u64, u64)` in a game that links libgcc is usually `/`
or `%`; decomp-repair `wide_division_libcall_operator` offers both (the fast judge scored the `%` child 0 as well,
so the app's judge or the helper's identity has to choose).
