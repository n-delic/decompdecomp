---
title: Scoped symbolic reads preserve coordinate order and direct relocations
kind: function
compiler: SN64 GCC 2.7.2 build 0001
evidence: verified
date: 2026-12-11
---

A 744-instruction N64 overlay routine matches under
`sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`. The final nonzero score, 40,
was two independent signed word loads in reversed order. The linked target loads Y into a1,
then X into a0, before the first random-state update. Each address is a direct relocation.

Qualifying just those two record member reads through `const volatile s32 *` made the
scheduler preserve Y then X, but scored 255. The first CSE pass expressed the X address
relative to the Y address pseudo. The post-loop CSE pass folded X back into a symbolic
memory operand. Y still used its address pseudo, which required an extra ADDIU before the
load. Qualifying the two original linker symbols as block-scoped volatile s32 objects
gave each load its own symbolic memory operand from expansion. Both existing addresses,
widths and the load order match, and the app judge saved the 744-word linked result at 0.

Earlier controls under the same profile started at 1020. Sequencing the real random cursor
commits and byte reads, giving the middle signed magnitude defined wrapping semantics,
and updating the actual X argument in place reached 535. Sharing the working distance
across the two outer checks gave 485. Using that same storage for the middle raw value,
with a separate magnitude result, gave 185. The nonnegative-first ternary fixed the
remaining negate operand (180). Reusing the distance local for the later scaled X offset
gave 40. The axis reads still short-circuit in X, Y, Z order, and the cursor commits and
byte reads alternate in their original order.

The exact result is verified for this function. Both symbolic aliases were checked
against the original record layout and the linked target. A repair that only pins typed
member reads still needs the two direct symbol addresses to reproduce the exact result.
