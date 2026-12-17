---
title: Naming a packet refill count before its branch
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A packet-buffer refill set the available count to a literal when the
existing count fell below a threshold. A local initialized to that
literal before the conditional changed register allocation. The store
to the packet buffer stayed in the refill branch.

With sn-n64-272-0001 and flags
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking measured
30,194 before the change and 30,164 afterward. The frame remained
0x198 and the compiler still emitted 11,840 instructions. Twenty-five
more aligned rows matched. The repair's generated source removes an
unused declaration from the initial probe and reproduces all of its
linked rows.
