---
title: Reusing a halfword for a native blue decode
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A native draw arm decoded blue into an unsigned halfword and packed
it into the high byte of the output. The decoded value was between
0 and 248. A signed halfword held blue in separate switch arms and
was idle in this arm. Reusing it preserved the value and the
unsigned conversion at the high-byte shift.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking
measured 31,789 before the change and 31,783 after it. The store and
reload moved from stack offset `0x16e` to the target's `0xa6`. The
reload still used a different destination register.
