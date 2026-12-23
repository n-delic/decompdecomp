---
title: n64 cpp virtual dispatch wide cast delta and late global pointer
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-23
---

An N64 80-instruction method dispatch with three C++ virtual calls (vtable entries of `s16` this-adjustment, pad,
method pointer), built by SN GCC 2.8.1 `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`. The saved m2c
draft scored 160 (two reordered rows and one extra `sll $a0, $a0, 2`).

Two independent source changes, measured with the app's judge:

1. The third call's receiver was `((void **)(obj)) + (*(s16 *)(vt + 0x40))`, which scales the delta by 4. Casting to
   `(s8 *)` gives the target's `addu $a0, $a2, $a0`: 160 -> 60.
2. The draft set `s8 *p = (s8 *)&sym;` at the top and stored the first call's result through `p`. The target takes
   the address after the call. `*(u16 *)((p = (s8 *)&sym) + 0x5AE) = f();`: 160 -> 100.

Both together: 0. A typed rewrite reaches 0 too (vtable records, separate object variables for the first two calls and
for the third, the pointer set after the first call). decomp-repair rules `wide_cast_vtable_delta_byte_add` and
`global_pointer_init_at_first_store` (#5244) reproduce 160 -> 60 -> 0 from the draft. A greedy run over the existing
families found neither (400 of 557 children judged).

Failed: initialising the pointer at the top with the typed rewrite (60), one object variable for all three calls (210),
`&sym + 0x5AE` written directly in the store with the pointer set afterwards (750: the offset folds into the address).

Evidence is one function.
