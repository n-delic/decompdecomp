---
title: Narrow the scaled texture-coordinate group together
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
families: cast_reads_narrow
date: 2026-12-12
---

An N64 renderer extracted two unsigned bytes from each packed texture
coordinate and multiplied each by 16. The results fit in signed
halfwords. The draft declared them as words and cast them at the
vertex stores.

Narrowing seven related coordinate locals together moved the linked
score from 225,959 to 221,824. The existing cast-reads repair's first
aggregate child reached 221,824 as well. Its individual early
children ranged from 223,080 to 225,959. Testing the aggregate child
before the isolated changes preserved the register-allocation gain.
