---
title: libgcc __udivmoddi4's multu/mflo/mfhi is inline asm: set it aside as SDK
kind: finding
compiler: SN GCC 2.7.2 (0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: controlled
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 399-instruction 64-bit unsigned divide in an N64 racing game (named unsignedDivMod64 by its callers, which are
libgcc's __udivdi3/__umoddi3/__divdi3): count_leading_zeros through a 256-byte table (0,1,2,2,3,3,3,3,4...),
`divu` + `break 7` steps of udiv_qrnnd_c, the remainder pointer as the fifth (stack) argument. It is libgcc2.c's
__udivmoddi4 from GCC 2.7.2, built by SN GCC 2.7.2 (0001) `-G0 -mips3 -O2 -mgas -meb -mhard-float` and asn64.

The source change, and the measured result before and after (scores, the judge used):

The function verbatim from `sn64-gcc-2.7.2-source/libgcc2.c`, with `umul_ppmm` written as
`__asm__ ("multu %2,%3\n\tmflo %0\n\tmfhi %1" : "=d" (w0), "=d" (w1) : "d" (u), "d" (v))`, compiled and assembled by hand
(cc1n64 under wibo, asn64, the PsyQ converter) is identical to the ROM in all 399 words apart from the unlinked
relocations. The app's judge refuses inline assembly, so the routine is SDK runtime code: it is now identified by
its image-bound digest in `consoles/n64/sdk_linked.py`.

Failed experiments that would otherwise be repeated:

- longlong.h's own MIPS `umul_ppmm` (`"=l" (w0), "=h" (w1)` outputs): byte-identical except `mfhi` scheduled before
  `mflo` at the one `multu`; the same with SN 0004/0006/2.8.1 and KMC 2.7.2 cc1, any `-mips`/`-mcpu`.
- C products: `(UDItype)u * v` then `>> 32` (adds `srl x,y,0` and moves, 1230-1440), a DIunion split (an extra
  `mfhi` copy, 755), separate `umulsi3_highpart` and `u * v` (two multiplies, 1378-2039). The best saved C after
  240 agent compiles was 4465.
- KMC 2.7.2 `-O1` (the compiler map's guess) is far off; `-O2` with the C forms above is 1495+.

What is controlled evidence and what is one function:

Controlled: the hand build reproduces the bytes. One function in one game; other N64 games carry the same routine
(four builds are already listed in sdk_linked.py), so check a new copy against this rebuild before spending compiles.
