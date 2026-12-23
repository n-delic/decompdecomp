---
title: With -g, a call result's sign-bit shift as an argument moves the float argument ahead of the nor
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: controlled
date: 2026-12-23
---

An N64 results-screen function (82 instructions) passes `(u32) ~findSlot(time, i) >> 0x1F` as the last argument of a
call whose first argument is a float kept in `$f20`. With the m2c shift, `mov.s $f12, $f20` is emitted before the
`nor`; the target has `nor`, the index arithmetic and the loads first and `mov.s` last. Writing the argument
`(s32) findSlot(time, i) >= 0` gives the target's order: 120 -> 0 (the app's judge), nothing else changed.

The library rule `nonneg_shift_test_inline` writes it (decomp-repair #4874). The same function also needed `-g`,
m2c's invented middle argument dropped, and `u8` byte parameters on the callee (`lbu`; an `s8` prototype loads with
`lb` while the callee's own bytes are the same either way).

One function; not tested without `-g`.
