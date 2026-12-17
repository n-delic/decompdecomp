---
title: Reversing inline vertex color writes
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

An overlay vertex stored two independently packed color halfwords. Writing RG
before BA restored the target order. The arithmetic and the surrounding
texture and depth stores remained in place.

With -G0 -mips3 -O2 -mgas -meb -mhard-float, the independently linked score
fell from 37,492 to 37,392 in one N64 draw function. The stack frame stayed
at 0x1a8.
