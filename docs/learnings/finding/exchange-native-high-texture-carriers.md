---
title: Exchanging the halfwords for successive high texture bytes
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A native draw path loads two unsigned packed texture words. It scales
their high bytes into a signed halfword and an unsigned record member.
Exchanging the carriers at their assignments and their two S stores
restored the first texture shift's target register.

With -G0 -mips3 -O2 -mgas -meb -mhard-float the linked score fell from
38,195 to 38,185. The earlier low-byte shift retained its matching
register, and the stack frame stayed at 0x1a8. This result comes from
one function.
