---
title: Add the byte-store base into the scaled-offset register in SN GCC
kind: function
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: controlled
date: 2026-12-11
---

A 71-instruction N64 routine added a scaled slot number to the base of a
byte array, then stored a byte through that record address. With the
source byte already held through a pointer, the only mismatched row
reversed the two input registers of a MIPS `addu`.

Writing the scaled offset first and adding the base in place recovered
the exact instruction. This example uses fictional names and offsets.

```c
destination = slot * 12;
destination += (s32)buffer;
M2C_FIELD((void *)destination, u8 *, 5) = *held;
```

The source and flags frozen in the SN GCC trials compare 5 for the
inline address with 0 for the staged form. Earlier source trials under
the same profile improved from 1655 to 755 with byte-array bases, to
210 with sequenced call inputs, and to 5 by staging the source pointer.
The measured prototype-only change scored 755 both ways. The final
comparison keeps the rest of the function constant. The compiler pass
responsible for the changed operand order remains unverified.
