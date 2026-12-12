---
title: Packed screen arguments as scalar reads
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: packed_screen_word_loads
date: 2026-12-12
---

A projected triangle publishes three vertex addresses, then passes
three packed screen words to an orientation test. The target publishes
all three addresses before it reads the screen words. With
`((Screen *)(offset + (u8 *)&screenBase))->packed`, SN GCC interleaved
the loads with the vertex stores and repeated some offset arithmetic.

Use `*(s32 *)((u8 *)&screenBase + offset)` for the whole word when the
union's packed member has type `s32`. The scalar address and the union
member are at the same aligned byte offset. In this case the compiler
reused the calculated offsets and emitted the three stores before the
three loads.

In a private N64 renderer, the linked-byte judge improved from 78,604
to 76,689. The compiled function stayed at 11,779 instructions with a
0x190-byte frame. The remaining differences in the three loads were the
order of the operands of the address adds. Assigning the union reads to
three separate scalar locals tied the original score. Putting them in
a three-element stack array raised the score to 82,265.
