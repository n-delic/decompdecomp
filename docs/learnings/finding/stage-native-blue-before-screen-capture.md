---
title: Staging native blue before the next screen pointer read
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A native draw computed the high byte of a blue and alpha halfword
after capturing the next vertex pointer. Moving only the blue
arithmetic ahead of that pointer read changed register scheduling.
The alpha read, color store and cursor increment retained their order.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the independently
linked and recorded score improved from 35,948 to 35,898 in one N64
draw function. Both candidates used a 0x1a8 stack frame.
