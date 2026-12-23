---
title: a float store to an array element keeps the next record member load below it (KMC GCC 2.7.2 -g)
kind: finding
compiler: KMC GCC 2.7.2 -g
evidence: controlled
date: 2026-12-23
---

A camera-start function of 142 instructions, `gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g`. The target adds a float
from a record's pointer member to a global, stores it into the second component of a three-float global, and only
then loads the same pointer member again for the third component. With the destination declared as a scalar
`extern f32`, the scheduler moves that next member load above the store: the app's judge said 180. Writing the store
as an array element (`sDefaultVec3[1] = ...` for `extern f32 sDefaultVec3[]`), which is what the target's three
adjacent floats are, kept the order: 0. A scalar spelled as `extern f32 X[]; X[0] = ...` also gave 0.

In the same function the first parameter as `s32` rather than `u8` (stored with `sb` either way) fixed the saved
registers' order: 360 to 180. `-g` itself was 880 to 360 (empty delay slots after `jal`).

This is one function. The library's chain from the machine draft (`symbol_address_local`, `narrow_widening`,
`scaled_offset_unk_base_descale`, `range_test_equality_pair`, `const_mul_shift_factor`, under `-g`, with
`prove_chain.py --max-judged` raised) also reaches 0 with the scalar declaration, because it reads the record through
casts instead of members, so no new repair was asked for.
