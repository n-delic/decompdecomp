---
title: Narrow an allocator result at the test and strided address
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

In a 115-instruction N64 draw-list routine, a callee returns a word. The caller checks its signed
low half against -1, then scales the same signed halfword to a byte offset in a row table. The target
keeps the word result in `$a0` and uses it for the two signed conversions. Its second conversion ends
in the same register as the completed address.

The source change, and the measured result before and after (scores, the judge used):

- The machine draft scored 3387. The matched sibling supplied a 36-byte row, a four-byte palette
  element, and the allocator pattern. This corrected the raw tagged draft's fourfold pointer scaling.
  The bitwise pair test needed positive nesting before the third condition so GCC emitted the two
  expected branch-likely stores. Giving the masked draw index a `u8` local removed a redundant mask on
  the release call while retaining the callee's declared byte argument.
- Those operations yielded a faithful isolated score of 40 with a narrow allocator-result local and
  a byte pointer addition.
- Retain the raw result in an `s32` local and write `(s16)` at the failure test and the stride use.
  The isolated score was 35. Changing only the byte address addition to word arithmetic scored 5.
- Both changes together scored 0. The unsigned address form
  `(void *)((u32)((s16)index * stride) + (u32)&table)` also scored 0, avoiding signed overflow in the
  address addition. The running app verified a typed equivalent at score 0 under its original profile.

Failed experiments that would otherwise be repeated:

Keeping the negative leading guard produced an OR of nonzero tests and a different branch sequence.
Forcing volatile argument copies or volatile stack locals disturbed the spill layout already produced
by GCC from the typed arguments. Caching a palette row pointer also changed four relocated loads into
a shared address calculation.

What is controlled evidence and what is one function:

The before/after scores are controlled changes on one function. The Rust `narrow_call_strided_address`
repair combines the confirmed final edits for a narrow allocator-result lifetime with a -1 guard and
a byte-stride address. Its unit test uses a synthetic body.
