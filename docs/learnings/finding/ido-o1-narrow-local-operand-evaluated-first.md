---
title: IDO -O1 puts a converted u16 local first in an addition, whatever the source order
kind: finding
compiler: ido-5.3 -O1 -mips1
evidence: verified
date: 2026-12-14
---

A 482-instruction HUD routine (`ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`) walked a text column:
`col = (width + col) & 0xFFFF;` twice, `width` a `register u16` set once from a `u16` field. The only two differing rows
were `addu $s1,$s6,$s1` where the target has `addu $s1,$s1,$s6`.

The `u16` local is converted to `int` where the `+` reads it, and the converted operand is evaluated first: writing
`col + width` compiles to the same bytes. Declared `s32` there is no conversion and the source order decides. A third
addition with an `s32` right operand in the same function was already right.

Measured with the app's judge (saved best 10):

- `col + width`, `width` still `u16`: 10.
- `s32 width`, `width + col` unchanged: 10.
- both together: 0, byte-identical.

Each half is neutral alone, so a one-step search cannot reach it: the whole library (1,113 children, uncapped) gave
nothing below 10. decomp-repair `widened_load_local_commute` offers the pair as one child. Widening keeps the value
only when every assignment is a load or cast of the declared type, and the local is never address-taken or stepped.

One function; the rule about which operand is evaluated first is read from the output, not from the compiler's source
(IDO has none here).
