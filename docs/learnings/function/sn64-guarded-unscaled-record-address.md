---
title: SN64 guarded record address uses an unscaled byte offset
kind: function
compiler: SN64 GCC 2.8.1
evidence: observation
date: 2026-12-11
---

In an N64 record-initialization loop, the target adds the original pointer
to a signed offset with a single `addu`. The sum is used for the guarded
word store. The offset begins at -16 and advances by 20. The target's
other record pointer advances independently by 20 bytes.

The inherited C added that byte count to a pointer-to-pointer, causing
another scale by the pointer size. Casting the base to `s8 *` before
the addition restores the target address. This changes the represented
address, so the separate target witness is required.

SN64 GCC 2.8.1 with `-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float
-mfp64` scored 105 on the scaled source and 0 after the byte cast. Both
the unfenced and fence-preserving byte-cast sources matched. These are
linked comparisons for one target.
