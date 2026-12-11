---
title: SN64 forwards a caller register unchanged into an indirect callback
kind: function
compiler: SN64 GCC 2.8.1
evidence: observation
date: 2026-12-11
---

An N64 wrapper reads a callback pointer and computes its first argument
from a record and a signed halfword displacement. The target loads that
argument into the first argument register and leaves the incoming second
argument register untouched through the indirect call.

The two direct callers provide the missing evidence. The matched caller
passes a pointer in the second argument register in the wrapper call's
delay slot. The other caller writes zero to that register at both of its
call sites. One caller uses an old-style declaration and the other uses
an inferred prototype.

Under SN64 GCC 2.8.1 with
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`, the inherited
one-argument wrapper and callback scored 320. Adding the second pointer
parameter to the wrapper and forwarding it as the callback's second
argument matched the linked target exactly.

The three argument-register writes document this wrapper's observed calls.
Changing an indirect signature in another function requires evidence
about its callers and callback contract. The registry supplies the wrapper's
assembly. Caller evidence for this match came from the project separately.
