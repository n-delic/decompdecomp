---
title: Restoring an already deferred vertex depth at its store
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-16
---

A projected-quad renderer captured a raw vertex depth in a private signed
halfword. It negated and narrowed that value when writing the output vertex
after a packed-color helper. The next vertex capture overwrote the scratch
before any subsequent read.

Assigning the narrowed result to the scratch as part of the existing output
assignment changed the output store's source register from v0 to a2, as in
the target. With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the isolated linked
judge improved from 40,969 to 40,824. The frame stayed at 0x1d8 bytes.

The released repair variants did not emit this exact candidate. The score
and register change are observations from this renderer and compiler build.
The repair tests cover the required overwrite and scope conditions.
