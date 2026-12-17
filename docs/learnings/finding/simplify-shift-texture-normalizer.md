---
title: Using a cast in a signed texture halfword helper
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A private inline texture helper sign-extended a value's low 16 bits
using a left shift and an arithmetic right shift. Returning the signed
conversion of the unsigned halfword preserves those low bits on the
target compiler.

With the flags -G0 -mips3 -O2 -mgas -meb -mhard-float, the linked score
improved from 39,080 to 39,079 after replacing that helper body. The
stack frame changed from 0x1d8 to 0x1a8. The target frame is 0x190.
The compiler still emitted 11,830 instructions.
