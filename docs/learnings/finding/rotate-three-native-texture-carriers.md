---
title: Rotate three native texture carriers
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-18
---

A native quad draw extracts two unsigned texture bytes from each word
and scales them by 16. The first S coordinate uses an arm-local signed
halfword. The second S and T coordinates use function-local halfwords.
All three values fit either signed or unsigned halfword storage.

Rotate the initializations and matching vertex-store operands as a
group. The former second T local carries first S, the former first S
local carries second S, and the former second S local carries second T.
First T and the shade channels keep their original assignments.

The linked score fell from 24,997 to 24,977 on an N64 renderer. Both
sources emitted 11,847 instructions with a 0x190-byte frame. Two scale
shifts and two texture stores gained their target registers, bringing
the exact aligned instruction count from 10,392 to 10,396.

The existing lifetime guards require all changed definitions and
consumers, bounded unsigned source words and a valid entry path. The
fixture exercises the three-way cycle and retains coverage for the
separate rotation that also moves a red channel.
