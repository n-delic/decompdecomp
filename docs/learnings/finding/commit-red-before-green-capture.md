---
title: Commit decoded red before capturing green from the same word
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A projected vertex decoded two RGB565 components into word
temporaries before committing them to halfword locals. Moving
the red commit immediately after its decode kept the independent
green and blue values intact and put the assembly masks in the
target order.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
full linked comparison measured 29,146 before and 29,116 after.
The two mask instructions became exact and their shifts still
used different registers. Trying the released
green-before-red order for a neighboring decode measured 29,188.
