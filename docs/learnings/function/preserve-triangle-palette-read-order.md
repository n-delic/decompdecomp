---
title: Preserve the first native triangle palette-read order
kind: function
compiler: SN GCC 2.7.2 (N64)
evidence: observation
date: 2026-12-19
---

A native triangle renderer read two texture halfwords through
volatile-qualified pointers. It read the neighboring palette
halfword through an unqualified pointer and decoded RGB565 green
by masking after the shift.

Use the same volatile-qualified access for the palette halfword.
Decode green by masking with `0x7E0` before shifting by three.
Both green forms extract the same six bits from the unsigned input.
The palette access stays at its original source location.

With SN GCC 2.7.2 `sn-n64-272-0001` and
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked judge score
fell from 23,399 to 23,334. The qualified read alone scored 23,629,
and the mask-before-shift form alone scored 23,558. Together they
restored the target's green `andi` and `srl`. The frame remained
`0x190` and the candidate emitted 11,855 instructions.

The linked result comes from one function. The weighted score
improved while the aligned exact count fell from 10,524 to 10,509.
The fixture covers the paired rewrite and rejects the shape with
an unqualified neighboring texture read.
