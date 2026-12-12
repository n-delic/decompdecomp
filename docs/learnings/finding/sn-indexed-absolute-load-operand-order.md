---
title: ASN64 orders indexed address additions differently for literals and symbols
kind: finding
compiler: SN64 GCC 2.7.2 build 0001 + ASN64 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-12
---

On an N64 fixed-RAM screen buffer, the target materialized an absolute address
with `lui`, added the index with `addu $at,index,$at`, then loaded through
`$at`. The draft used an external label for the buffer's base and assembled
the addition as `addu $at,$at,index`.

- An isolated assembly probe compared `lh destination,Symbol(index)` with
  `lh destination,0x801085BC(index)`. The pinned 0001, 0004, 0006 and 2.8.1
  assembler packs all put the temporary first for a symbol and the index
  first for the literal. Adding a constant bias to a symbol kept the symbolic
  operand order.
- In the renderer, spelling the fixed address directly in C recovered the
  target order at all 36 affected loads. Moving the symbol to the other side
  of the C sum or changing to the 0004 assembler did not change the macro
  that caused the difference.
- The older judge gave the literal candidate 85,211 and the symbolic
  candidate 74,591. It charged two operand differences per load because
  the target had automatic symbol annotations and differed in length. With
  identical address-producing sequences annotated on both sides, the same
  literal candidate scored 74,411 and the symbolic score stayed 74,591 in
  the isolated ROM judge. Both candidates retain outstanding code and table
  differences.

The assembler probe verifies operand order independently. The scores and load
count describe one function. The source change applies to a known fixed
address, where the literal's high and signed low halves reconstruct the target
base and the complete three-instruction sequence can be compared as encoded.
