---
title: Reversing adjacent texture stores with a halfword narrowing helper
kind: function
compiler: SN GCC sn-n64-272-0001
evidence: observation
date: 2026-12-14
---

An N64 renderer stored the second projected vertex's S coordinate through
an inline signed-halfword narrowing helper and stored T directly. Moving
the T store immediately before S lowered the live byte-judge score from
61,285 to 61,095 with `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`.
The compiler kept the 0x1a8-byte stack frame.

The helper only narrows its scalar argument. Both operands are unescaped
locals and the two assignments write distinct halfwords of the same vertex.
Reversing the corresponding stores for the first projected vertex instead
scored 61,295 from the same baseline.
