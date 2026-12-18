---
title: Keep the byte offset first in a native halfword load address
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A native palette lookup added a byte offset to a halfword table
pointer. Writing the addition as
`*(u16 *)((u32)offset + (u32)table)` kept the offset register first
in the target's `addu`. Swapping the operands of the byte-pointer
expression left the generated instruction unchanged.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
the full linked score dropped from 28,616 to 28,611. Only the two
input operands of that addition changed. The output address, load
width, and linked instruction count stayed the same.
