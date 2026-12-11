---
title: Byte selector arithmetic survives a one-shot load fence
kind: finding
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-11
---

An N64 display-list builder walks signed halfword links into a vertex table, then
packs commands in batches. One command arm tests an unsigned byte selector
against zero. Its target still scales the narrowed selector and inserts it into
the command word on that arm.

- First CSE propagated the zero branch fact and deleted the scaling. Give the
  narrowed selector one local shared by the test and payload, then wrap the
  arm's real byte attribute load in `do { attribute = row->attribute; } while (0);`.
  Keep that local live across the one-shot loop's end. The compiler preserves
  the shift and mask operating on the same register that held the selector
  before the branch. Repacking the disjoint byte and command flag as
  `selector_bits | ((u8)attribute | flag)` also restores the instruction order
  in this command arm. The linked app judge improved 495→385→185.
- The load fence raised the row pointer to 32 weighted references over 218
  live instructions. This gave it global allocation priority .734, ahead of
  the narrow batch count at 6/19 (.632). A separate one-shot wrapper around
  the real field store that advances the output buffer by the scaled count
  raised the count to 7/19 (.737). This restored both saved registers, and the
  linked app judge improved 185→100. The wrappers are compiler scaffolding.
- Recomputing the low byte as `i - (i & ~255)` survived first CSE but added
  three instructions. Fencing the selector expression itself did not preserve
  the desired sequence. The constant-only fence hoisted a register constant,
  and removing either CSE jump traversal option left the unfenced draft's
  payload arithmetic folded. Wrapping just the count definition or both the
  definition and its consuming store worsened the allocation.

These are controlled comparisons of one 267-instruction function under one
compiler profile. The linked judge measured the improvements. The allocation
counts came from a diagnostic build with pass dumps. The Rust
`loop_ref_weight_fence` extension reproduced 185→100 with its generated
child. [decomp-repair #2893](https://github.com/RetroReversing/decomp-repair/pull/2893)
