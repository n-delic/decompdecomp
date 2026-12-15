---
title: Exchange T carriers across two overlay vertices
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-15
---

A projected overlay loaded its first and second vertex T coordinates from
the scratch texture's bytes 1 and 3. Both captures computed a signed
halfword in the range 0 to 4,080. Two initialized function-local halfwords
held them until their respective stores, one vertex advance apart.

Exchange these two bindings at the captures and at the stores. Each T
coordinate still comes from its original byte and goes to the same vertex.
The measured linked score improved from 56,666 to 56,606. Both builds
emitted 11,806 instructions with the same 0x1c8 stack frame. The number of
exact aligned rows fell from 9,742 to 9,740 while the weighted score
improved. Exchanging the first T with the second S, including the tested
decode-order variant, scored worse. The observation is specific to this
function and compiler profile.
