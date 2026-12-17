---
title: Reusing the full-width shade clamp on projected red
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

The split_full_width_scaled_halfword_commit repair also improved
a projected red clamp in the same N64 draw function. It replaced
the preliminary halfword store and conditional overwrite with
one assignment in each branch of the original signed comparison.

Under -G0 -mips3 -O2 -mgas -meb -mhard-float, the existing Rust
registry emitted the exact source that independently linked at
36,068 from 36,129. The frame stayed at 0x1a8. Moving a different
clamp in the same path had raised the score to 36,438.
