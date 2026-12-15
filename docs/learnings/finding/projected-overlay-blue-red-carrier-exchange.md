---
title: Exchanging the packed blue and red carriers of adjacent overlay vertices
kind: finding
compiler: SN Systems GCC 2.7.2 (as0001), -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A projected quad overlay in an N64 renderer captures blue and red from
distinct RGB565 words into unsigned halfwords. The second vertex consumes
blue as the high byte of its blue-alpha field. The next vertex consumes red
as the high byte of its red-green field.

Exchanging the two bindings at their captures and consumers changed the
linked score from 56,301 to 56,247. The frame stayed at 0x1c8 and the
compiler emitted 11,809 instructions in both builds. The source preserves
the captured values, expression order, and output stores.

Applying the corresponding exchange to the other two overlay arms scored
60,161 and 57,021 individually. Applying it to all three scored 60,837.
These measurements are observations on one function. A controlled test
checks that the repair preserves existing red-green proposals and requires
a vertex cursor advance between the two color stores.
