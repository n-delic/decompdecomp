---
title: Clamping scaled blue from its stored halfword
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A projected draw computed a signed fixed-point quotient in a temporary,
stored it in a separate unsigned halfword, then checked the signed
halfword interpretation of the temporary against 256. Folding the
quotient into the destination and checking the signed halfword
interpretation of that destination changed how the compiler scheduled
the store. The scaled halfword store moved before the test, and the
branch gained the original empty delay slot.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the independently linked
and recorded score improved from 27,482 to 27,173. Three target
instructions became exact. The newly placed store used the correct
register and still had a different stack offset. The stack frame
remained 0x198 and the emitted function gained one instruction.

The `inplace_scaled_halfword_clamp` repair uses the destination's
declared halfword type for the assignment and preserves the signed
halfword comparison. It requires distinct private storage for the
temporary and scale, and proves that deleting the quotient assignment
cannot change a later read.
