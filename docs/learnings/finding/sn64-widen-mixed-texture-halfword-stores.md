---
title: Widening a scaled UV local changes scheduling before mixed halfword stores
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

An N64 renderer stored the third vertex’s T coordinate through a signed halfword field in some switch arms and through a signed halfword pointer at vertex byte offset 10 in others. Every assignment to that coordinate multiplied an unsigned byte by 16. Changing its shared local from `s16` to `s32` preserved every stored value.

The project judge saved 64,939 from 65,364, and the isolated judge reproduced both scores. The compiler emitted 11,789 instructions and kept its 0x190-byte stack frame. Changing only the signedness of the same local left the score at 65,364. Widening the third vertex’s S and T together raised the score to 67,748.
