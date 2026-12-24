---
title: old_agbcc: a cast address folds an all-ones OR away, the symbol's address keeps it
kind: function
compiler: old_agbcc -mthumb-interwork -O2
evidence: verified
date: 2026-12-24
---

A screen fade routine (208 instructions) has `ldr r2,=0xFFFF; adds r7,r2,#0; ldrh r0; orrs r0,r7; strh r0` for the first
`rec->flags |= 0xFFFF` of a fixed IWRAM record.

With the record written as `(Rec *)0x03004AE0`, old_agbcc folds that OR to a plain store of 0xFFFF (905). With
`*(vu16 *)&rec->flags` it loads but still has no `orrs`. With `extern Rec D_03004AE0;` and `&D_03004AE0` and the plain
`|=`, the `orrs` stays. Scores, one judge: the cast-address volatile source 465; symbol alone 465; plain `|=` alone 905; both
60; both plus an inline that reads `rec->value` itself (not as a parameter `f(rec, rec->value)`, which loads it before the
inline's constant) 0.

One function: the judge accepted it, so the shape is known to be right there; it is not a universal rule.
