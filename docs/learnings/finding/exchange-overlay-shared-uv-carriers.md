---
title: Exchange shared texture halfword uses in one overlay
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

On a projected draw path, both first overlay S and T coordinates were held
in function-local signed halfwords. One of the same locals also held a base
texture coordinate earlier in the case. The overlay initialized both from
unsigned bytes times 16 before either was read, and neither overlay value
was live on an exit from that phase.

Exchange the S and T bindings in the overlay's captures and output stores.
The earlier base use has its own lifetime. The linked judge improved from
56,671 to 56,666 with 11,806 emitted instructions and a 0x1c8 stack frame
in both candidates. One additional aligned instruction became exact.
Trying the exchange in a neighboring overlay from the same input
regressed to 56,676. The scores describe one function and compiler profile.
