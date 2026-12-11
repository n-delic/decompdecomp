---
title: SN GCC forwarding two halfword arguments with a wide call contract
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-11
---

A 64-instruction N64 routine saves two incoming integer arguments, calls
other routines, and forwards the low 16 bits of both saved values. The
target explicitly masks both values. All three observed direct calls
passed small nonnegative constants, which is compatible with either a
signed word prototype or an unsigned halfword prototype.

These linked ROM-judge trials used the SN profile above.

| Source shape | Score |
| --- | ---: |
| Original wide definition and two explicit masks | 60 |
| Only the first parameter narrowed, its mask removed | 60 |
| Both prototype-style parameters narrowed, with their masks retained | 0 |
| Both prototype-style parameters narrowed, with their masks removed | 0 |
| Wide definition, casts at the call in place of the masks | 60 |
| Wide definition, two narrow locals initialized from the parameters | 295 |
| Original wide prototype and narrow parameters in a K&R definition | 0 |

The wide source previously scored 530 under KMC GCC 2.7.2 with
`-G0 -mips3 -mgp32 -mfp32 -O2`. The exact K&R variant retains the
wide prototype. Default argument promotions make the narrow definition
compatible with that prototype on this 32-bit target. Inside the body
the unsigned-short conversion takes the low 16 bits, and passing that
value to the explicitly declared signed-word callee keeps the same
nonnegative value as the original mask. The target keeps both mask
instructions even when the source uses the narrow values directly.

This case establishes the effect of the two declared parameter modes
together. The allocator decision responsible for the effect remains
unverified. The registry requires both parameters to be used solely
in the masked arguments.
