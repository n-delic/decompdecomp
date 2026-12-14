---
title: SN 2.8.1 counter post-increment inside a call argument
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

A 41-instruction N64 leaf (SN GCC 2.8.1, the flags above) bumps a counter behind a pointer parameter and passes a
value computed from it to a call with six arguments. The target loads `*p` once, computes `old * 7 + 15` (sll/subu
on the old value), stores it to the argument's stack slot, and only then stores `old + 1` back, just before the
`jal`. m2c wrote `t = *p; *p = t + 1; f(..., (*p) * 7 + 15, 7);`: the store came first, the add before the shift,
and the argument was the new value (270 under every SN 2.8.1 and KMC profile).

The source change, and the measured result before and after (scores, the judge used):

`f(..., ((*p)++ * 7) + 0xF, 7);` with the two statements and the temporary removed: 270 -> 0 (fast_judge under the
function's own profile and under `-G0 -mips3 -O2`; the app recorded the match). Writing the old value from the
temporary (`t = *p; *p = t + 1; f(..., t * 7 + 0xF, 7)`) keeps the store before the argument (still not exact): the
increment has to be part of the argument expression for the compiler to emit the store after the argument's
stack store. decomp-repair family `increment_into_call_argument` emits that child from the m2c draft.

Failed experiments that would otherwise be repeated:

- Reading the temporary in the argument, store kept as a statement before the call: two extra rows (store first).

What is controlled evidence and what is one function:

One function. The ordering (a post-increment inside an argument stores after the outgoing argument stores) is a
hypothesis about how SN 2.8.1 expands the call's arguments before the side effect, not read from the compiler source.
