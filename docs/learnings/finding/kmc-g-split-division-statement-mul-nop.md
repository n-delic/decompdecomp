---
title: A missing nop before mul.s under -g: split a multiply-then-divide into x = a * b; x /= c;
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:
An N64 contact-impulse routine (124 instructions, KMC GCC 2.7.2, three-component vector calls and two dot products).
The target is `add.s; nop; mul.s; add.s; lwc1; add.s; div.s; mul.s`, the first `mul.s` being the numerator of a
quotient that the scheduler moved up among the denominator's sums. Matched neighbours use `-O2 -g`.

The source change, and the measured result before and after (scores, the judge used):
The app's judge. Saved best 360 under `-O2`; the same C under `-O2 -g` 100 (only the `nop` missing). Then

    k = (mass * dot) / (w + dot2);      ->      k = (mass * dot);  k /= (w + dot2);      (two lines)

is 0 under `-O2 -g`. The split is one child of the library family `compound_operand_split`.

Failed experiments that would otherwise be repeated:
`-O2` without `-g` stays at 360 for the unsplit C (two extra nops and another epilogue order).

What is controlled evidence and what is one function:
One function. The mechanism (the numerator's `mul.s` getting a line entry of its own, which ends the textual state
that KMC's assembler uses to decide on the VR4300 nop) is in
`finding/kmc-debug-label-mulmul-nop.md`; that it explains this case is inferred, not traced.
