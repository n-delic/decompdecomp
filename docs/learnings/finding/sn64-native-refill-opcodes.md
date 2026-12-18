---
title: Sharing opcode storage in consecutive packet refill arms
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

Three consecutive native draw arms refilled a packet when the remaining
count dropped below two. Each refill could emit a link word or an end
word. Assigning those two constants through one local unsigned word per
refill made all six opcode loads use the target register. The refill
count kept its original expression.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the independently linked
and recorded score improved from 25,661 to 25,631. Both candidates kept
the 0x198 frame and emitted 11,846 instructions. The six opcode loads
became exact, taking the exact target row count from 10,342 to 10,348.
Staging the count along with the opcodes in the same three arms raised
the score to 28,342.

The `stage_native_refill_opcodes` family in
`stage_packet_refill_control_words` checks the refill count and the
two typed opcode stores. It can apply the rewrite to neighboring
arms of one switch.
