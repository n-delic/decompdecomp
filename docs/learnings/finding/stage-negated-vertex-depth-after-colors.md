---
title: Holding negated depth through packed vertex writes
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

The second projected vertex captured and negated its depth into a
signed halfword. It then wrote the texture and packed color fields
and committed the saved depth before advancing the output cursor.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking
measured 32,958 for the direct depth store and 32,943 for the staged
signed value. The source depth load, a texture store, and the byte
load for alpha matched. The next vertex's address loads moved.
Holding the signed raw depth until the final negation scored 33,273
on the same starting source.
