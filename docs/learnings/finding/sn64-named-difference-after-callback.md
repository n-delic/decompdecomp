---
title: Naming a local difference can preserve the subtraction after a callback
kind: finding
compiler: SN64 GCC 2.8.1 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-12
---

An indirect call returned a signed word that was reduced by the count minus
one. In this case the target formed the callback's byte-addressed receiver in
the call's delay slot, then emitted the local decrement and subtraction in
separate instructions.

Changing `callback(receiver) - (count - 1)` to
`callback(receiver) - (named_sum = count - 1)`, with a fresh local
`int named_sum`, took the app judge from 155 to an exact match. The local
count had the same signed-word type and its address did not escape. The
assignment keeps the callback and its receiver expression intact.

A replay of the existing Rust `named_sum_difference` family produced
the saved exact source byte for byte. This result establishes the behavior
for one function and compiler profile. The added temporary needs the type
of the original arithmetic expression so that the assignment preserves
the value used by the outer subtraction.
