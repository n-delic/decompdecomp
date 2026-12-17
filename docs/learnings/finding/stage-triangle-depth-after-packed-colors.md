---
title: Capturing raw vertex depth before grouped texture and packed color stores
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

Capturing the raw unsigned depth before the two scoped texture stores
kept the screen read at its original point. Negating it at the final
depth store, after the packed red-green and blue-alpha stores, let the
compiler keep the original value in the target register. The texture
and color inputs were non-escaping locals.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking
measured 33,503 before this change and 33,213 after it. The raw load, a
texture store, the late depth negation and the final color and depth
stores matched. The repair keeps the screen read in place and changes the order of writes only between distinct fields of
one output vertex.
