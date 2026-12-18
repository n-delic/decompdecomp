---
title: Rotate three captured halfwords for two consecutive native texture vertices
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A native quad captured the second vertex's T and the third
vertex's S and T in three ordinary halfwords. Rotating the
three assignments and their respective consumers preserved the
coordinate values and gave both of the third vertex's stores
the target registers.

With `sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float`,
full linked comparison measured 28,848 before and 28,798 after.
Ten more aligned instructions became exact with the same
candidate instruction count. Swapping only the two T carriers
measured 49,314 because allocation also changed elsewhere.
