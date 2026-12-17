---
title: Cycling RGB565 shade bindings when blue is packed at capture
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

Three simultaneously live RGB565 components can exchange their halfword
locals with an unused texture local from another switch arm. The
existing repair recognized an unsigned read of the second blue
component. The same binding change applies when the second blue is
shifted into its packed position at its only read. Blue and green
remain in range for either signed or unsigned halfword storage, and the
packed value stays in its original word local.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking
measured 34,030 before the change and 34,018 after it. The first blue
and second green spills matched at stack offsets 0xa6 and 0xb6.
Combining the binding change with deferring the shift to the final store
scored 34,208. Keeping the capture expression fixed preserved the
benefit.
