---
title: a GBA split leaves libgcc's __udivdi3 unnamed, so a 64-bit division cannot link until it is named
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-23
families: split_u64_libcall_operator
fix: A call with `(0, 1, x, 0)` into an unsplit routine that calls udivsi3/umodsi3 and returns both words is `0x100000000ULL / x`; name the routine `__udivdi3` with rename_symbol, then write `/`.
---

What the function (or case) looked like and the exact compiler and flags:
A 68-instruction GBA initialiser, `old_agbcc -mthumb-interwork -O2`, storing 2^32 / rate to an 8-byte global. The target
of its `bl` lies in bytes no function covers (the split shows them as a data symbol).

The source change, and the measured result before and after (scores, the judge used):
`*(u64 *)A = 0x100000000ULL / x;` scores 10 until the routine has the name `__udivdi3` (`rename_symbol` on the data
symbol at its address), then 0 with the other edits (app judge). The explicit call with m2c's four word arguments and
`SECOND_REG` does not link.

Failed experiments that would otherwise be repeated:
Calling it as `sub_ADDR` or `_ADDR`: neither is a known name.

What is controlled evidence and what is one function: one function. The routine was identified by reading it: no sign
tests, a 64-bit operand pair, and the quotient returned.
