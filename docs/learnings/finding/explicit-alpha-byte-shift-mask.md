---
title: Explicit byte mask on a shifted vertex alpha
kind: finding
compiler: SN N64 GCC 2.8.1
evidence: observation
date: 2026-12-01
---

In a 516-instruction N64 particle renderer, a 16-bit local held a product
shifted right by eight. Each use stored it into an unsigned byte member.
SN N64 GCC emitted a logical right shift while the target had an
arithmetic right shift.

Apply an explicit low-byte mask when assigning the local. The unsigned
byte stores already truncate to that same byte. Both a staged product and
the inline signed expression `((alpha * fade) >> 8) & 255` reproduce the
arithmetic shift and emit a new mask instruction. This changed the
running ROM judge's score from 1222 to 1137 with `sn-n64-281` and
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`. With
`-mfp32` replacing `-mfp64`, the diagnostic score went from 977 to 902.

Applying the mask only at one or every byte store dropped it during
compilation and brought back the logical shift. Narrowing the product
before shifting, as well as ordering the first vertex conversions through
explicit temporaries, failed to improve the score. The result is a paired
observation on one function and does not establish the compiler pass
responsible. The repair is in decomp-repair pull request #2435.
