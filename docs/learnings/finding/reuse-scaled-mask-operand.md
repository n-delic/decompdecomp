---
title: Reusing the packed input after its final color extraction
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

Three projection branches used the same integer temporary for the
final mask of a packed 16-bit color, then multiplied it by eight.
Each packed input was a plain local with no later uses. Writing the
mask back to the original local and multiplying that local let the
compiler allocate different registers for the color components.

With sn-n64-272-0001 and flags
`-G0 -mips3 -O2 -mgas -meb -mhard-float`, independent linking measured
30,276 before the change and 30,228 afterward. The linked length and
0x198 frame stayed the same. Folding the mask into the multiplication
in those three branches scored 30,283. The repair offers the in-place
rewrite at each site and a combined proposal for sites that share the
temporary, destination, mask, and multiplier.
