---
title: Call arguments read before a global's save and store
kind: finding
compiler: sn-n64-281 -O2 -mfp64
evidence: controlled
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:

A 714-instruction N64 model loader (SN64 GCC 2.8.1, `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`)
saves a global stream pointer, sets it, and calls a parser with two fields of the model:
`saved = G; G = stream; f(PTR(model, 0x14), U16(model, 0x30));`. The target reads both arguments first and fills the
call's delay slot with the store: `lw $a0, 0x14($s3); lhu $a1, 0x30($s3); lw $s0, %lo(G)($v0); jal f; sw $s5,
%lo(G)($v0)`. In source order the candidate loaded and stored the global first, the argument loads after it.

sched1 may not move a load above a store it cannot prove does not alias, so loads written after a store to a global
(or through a pointer) stay after it; the target's order needs the loads to come first in the RTL.

The source change, and the measured result before and after (scores, the judge used):

`{ s32/void* a0 = PTR(model, 0x14); a1 = U16(model, 0x30); saved = G; G = stream; f(a0, a1); }`: 3395 -> 2425 with the
app's judge, a 40-instruction region matching, and two later regions matching once the offsets realigned. decomp-repair
`call_args_before_stores` (#2832) offers it: one child per number of preceding assignments moved over.

Failed experiments that would otherwise be repeated:

Locals of the arguments' own types (`__typeof__(U16(...))`, a `u16`) gave 3185: the `u16` local adds its own extension.
The promoted type (`__typeof__((arg) + 0)`, `int` for the `u16`) gives the 2425.

What is controlled evidence and what is one function:

One function, one call; the aliasing rule is sched.c's.
