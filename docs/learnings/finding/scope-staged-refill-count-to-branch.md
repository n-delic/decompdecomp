---
title: scope staged refill count to branch
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-18
---

A native N64 packet refill had already reused a word local for both the
constant bucket count and the updated reserve address. Its constant
initializer was just before the low-water test. Every use of the local
was inside the refill branch.

Moving the declaration and its constant initializer into that branch
put the count load, count store and reserve address store in the target
register. The linked score fell from 24,108 to 24,093. The 0x190 frame and
11,850 emitted instructions were unchanged. An independent link
reproduced the full comparison. A fixture verifies that the repair
keeps the wider scope when code after the branch still reads the local.
