---
title: old_agbcc low bit tested and set is a signed one-bit field
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags:
A 128-instruction GBA object loop. The target tests a byte with `lsls r0, r2, #0x1F` and sets the bit with
`mov r0, sl; orrs r0, r2; strb r0` (the OR lands in the constant's register).

The source change, and the measured result before and after (scores, the judge used):
`t = x; if ((t << 0x1F) == 0) { x = (u8) (1 | t); }` gave `orrs r2, r0` (10). Written on a
`struct { s32 low_ : 1; s32 rest_ : 7; }` as `if (!b->low_) { b->low_ = 1; }`: 0 (app judge).
The other edits of the function (482 -> 10): a word-width global read by its symbol, the `(void)&t;` fence
dropped with the temp read again, an `a || (b && c)` body split into `else if`.

Failed experiments that would otherwise be repeated:
`u8`, `u16`, `u32` and `int b0 : 1` fields (640-665); the bit-field store with the temporary's test kept (10);
a constant staged in a local before the `|` (2360 for a declared `k = 1; k |= t;`, 10 for `k | t`); swapped operands (10).

What is controlled evidence and what is one function:
One function. decomp-repair rule `arm_low_bit_test_signed_bitfield` (#4905) does the step.
