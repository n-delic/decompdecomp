---
title: Inlining a native packed add with the mirrored alpha first
kind: finding
compiler: SN64 GCC 2.7.2 as0001
evidence: observation
date: 2026-12-17
---

A native triangle renderer used a block-local word for a shifted blue
component. The block had a single subsequent store that added a private
mirrored alpha byte to that word.

Inlining the shift with blue still first tied the original. Inlining
with alpha first improved the isolated linked score from 39,771 to
39,656 with `-G0 -mips3 -O2 -mgas -meb -mhard-float`. In the affected
window, the two shift instructions aligned to their target opcodes, with
some remaining register and publication-order differences. The frame
remained 0x1d8 bytes and the candidate still emitted 11,829 instructions.

The repair applies to a standalone block with a pure initializer and
one use. The linked score is an observation from one renderer.
