---
title: Comparing the stored halfword before fixed-point shade saturation
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A fixed-point blue channel divided a signed product by 4096, copied the
result to a signed halfword and saturated the narrowed result at 255
when it reached 256. Writing the quotient directly to the halfword
and testing that local gave the compiler the same narrowed comparison.
The temporary's earlier uses were preceded by a write and it had no
later reads.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
independent linking measured 29,978 before the change and 29,669
afterward. The candidate gained the target shift after division, two
instructions used to sign-extend the comparison input, and the
clamp branch's `nop` delay slot. It also emitted the missing halfword
store, which still used stack offset 0xA6 in place of 0x166.
The stack frame stayed at 0x198.

Keeping the same stored comparison for the neighboring red channel
scored 30,049. Applying it to the green channel scored 50,444.
