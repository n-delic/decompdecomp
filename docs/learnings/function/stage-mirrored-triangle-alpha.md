---
title: Stage the scalar behind a mirrored triangle alpha byte
kind: function
compiler: N64 SN GCC 2.7.2 (sn-n64-272-0001)
evidence: observation
date: 2026-12-19
---

A triangle draw branch initializes three alpha channels before checking
whether its packet bucket needs a refill. The first two channels each
have a byte record and a scalar mirror. In the measured source, the
first record's initializer also assigns the last alpha scalar, and the
second record is initialized before its scalar mirror.

Assign the second scalar first, then the first scalar, first byte record,
second byte record from its scalar, and last alpha scalar. Keep the
palette lookup and reset in their original order after the defaults.
All alpha destinations are ordinary private locals and receive the
same bounded byte value.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, the linked score fell from
22,307 to 22,302. Both candidates emitted 11,854 instructions. The only
changed linked comparison row initializes the last alpha in `$s7`
instead of `$t1` in the packet refill branch's delay slot. Independently
naming the two byte defaults scored 22,312. Reversing the record
initializations without staging the second scalar scored 22,309 and
swapped the two byte stores. The preceding Rust registry returned
1,081 proposals and did not produce the winning source.
