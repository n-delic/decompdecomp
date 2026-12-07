---
title: Add scaled indices before adding a byte-address base
kind: finding
compiler: SN Systems GCC 2.8.1 for Nintendo 64 (sn-n64-281)
evidence: verified
date: 2026-12-06
---

A 30-instruction N64 routine passed two fields from a table entry to a call.
SN Systems GCC 2.8.1 (`sn-n64-281`) compiled it with
`-G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64`.

The score-10 source cast a scaled column index to a pointer and then updated
it with the sum of a scaled row index and a saved byte-pointer base. The
target added the two scaled indices before adding the base. Folding both
assignments into one expression with the two products first and the base cast
to `s32` last reached score 0 in the exact local judge and the running app.
The expression kept the existing base load and introduced no locals.

Three variants staged the address arithmetic in explicit locals. Each scored
1390. They moved another argument through an incoming argument register and
changed the branch and its delay slot. The older `address_association` family
offered no variant on the score-10 source.

The score change is verified for this one function. The order of the written
sum may steer the compiler's addition schedule. The compiler pass responsible
for that choice is unconfirmed.
