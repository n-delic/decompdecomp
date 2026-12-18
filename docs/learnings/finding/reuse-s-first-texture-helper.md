---
title: Reuse an S-first helper for projected texture writes
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-18
---

A projected quad draw used a static inline helper to write T and then S
to distinct signed halfword members of the same vertex. S passed through
a helper that converts a value to an unsigned halfword and back to a
signed halfword. On this target that conversion preserves the bits of
the signed halfword already passed to the helper.

Calling an existing inline helper that writes S and then T changed
the schedule for one vertex. The linked score fell from 25,007 to 24,997
with the same 0x190-byte frame and 11,847 emitted instructions. The two
texture stores put their values at the expected member offsets. Their
registers still differed, so the exact aligned instruction count stayed
at 10,392.

The repair recognizes existing helper bodies and distinct ordinary
signed halfword members on a typed cursor. Its synthetic fixture
exercises the call replacement and rejects a second cursor, volatile
members or inputs, a changed helper body, and a macro alias. The link
measurements describe one renderer.
