---
title: Reusing an idle green halfword in a native vertex tail call
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

Moving the third green component to another halfword freed its former
local in a native quad arm. Reusing that local for the fourth green
component kept the RGB565 decode and the value passed to the inline
vertex tail unchanged. The same local still carries green in sibling
arms.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking
measured 32,937 before the fourth binding change and 32,931 after it.
The fourth green spill matched at stack offset 0xce. The third green
spill at 0xbe remained exact.
