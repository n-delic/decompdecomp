---
title: m2c reads sb/sh stack stores as outgoing call arguments
kind: finding
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

One 109-instruction effect-emitter setup in an N64 game, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`.

The target writes a local record before a call: `sb $aN, 0x18($sp)`, `sb 0x19($sp)`, `sh 0x1A($sp)`, then passes
`$sp + 0x1C`. m2c drafted `copyVec3(&sp1C, src, arg1, 6, 9)`: it took the three stores for outgoing arguments 3 to 5
and dropped them. o32 writes outgoing stack arguments with `sw` (narrow values are promoted), so a `sb`/`sh` to an
`$sp` slot is a store into a local, never an argument.

The source change: drop the extra arguments, declare one record from 0x18 (two `u8`, a `u16`, then the vectors and
floats m2c split into separate locals) and store its header before the call. Score 4621 (saved best; 3014 under `-g`)
to 0 at the first compile; 1260 without `-g`.

The tell: a matched callee that takes fewer arguments than the draft passes (`signatures.py` says `extra-argument`)
while the frame has narrow stores just below the first argument's address.
