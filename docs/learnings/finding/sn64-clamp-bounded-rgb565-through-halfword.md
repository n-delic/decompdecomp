---
title: Clamping a bounded RGB565 scale through its stored halfword
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-18
---

A projected color path stored the quotient of a signed fixed-point scale
into an unsigned halfword and checked the original word against 256.
The decoded RGB565 green lane is at most 252 and the scale comes from a
signed halfword load. After dividing by 4096, the quotient has a magnitude
of at most 2016. Comparing the signed interpretation of the stored
halfword therefore preserves the clamp for both signs.

With `-G0 -mips3 -O2 -mgas -meb -mhard-float`, folding the temporary into
the existing halfword and comparing that halfword improved the
independently linked and recorded score from 27,173 to 27,159. One more
target instruction was exact and six target-indexed comparisons changed.
The stack frame remained 0x198.

The bounded case of `inplace_scaled_halfword_clamp` checks the local
RGB565 decode, scale load and unobserved quotient before offering this
rewrite. Apply the earlier signed-halfword compare case separately when
the original expression already narrows before comparing.
