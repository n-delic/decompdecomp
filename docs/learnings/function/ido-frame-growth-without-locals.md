---
title: IDO -O1, stack rows only, and the C declares no locals: the whole frame growth is unused locals
kind: function
compiler: ido-7.1 -O1
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

- A 45-instruction N64 function that copies nine floats to globals when a call says so, `ido-7.1 -g3 -O1 -mips1 -G 0
  -non_shared -Xcpluscomm -Wab,-r4300_mul`. Its saved C, the machine draft, scored 53 without `-g3` and 7 with it
  (finding/ido-g3-keeps-codegen-order.md).
- The seven rows left were stack offsets: `addiu $sp, $sp, -0x38` against `-0x18`, with `$ra` at 0x14 in both. The draft
  declares no locals, so nothing named the hole.

The source change, and the measured result before and after (scores, the judge used):

- `s32 pad[8];` as the function's only local, 7 -> 0, recorded by the app's judge from an exact `compiler_experiments` trial.
- decomp-repair `inferred_frame_reservation` (`frame_padding_repairs.positioned_variants`), which the app already runs for IDO
  7.1, makes the edit now: it returned nothing for a function that declares no locals.

Failed experiments that would otherwise be repeated:

- `ido_sp_frame_gaps` needs one `spXX` local to measure from. `frame_gap_scaffold` answers the symptom, but the app runs it
  for KMC GCC only. `unused_frame_padding` measures the hole below the lowest saved register, and IDO's unused locals are
  above it here, so its child is the wrong size.

What is controlled evidence and what is one function:

- One function. Which locals the original declared is not known, only that they took 25 to 32 bytes: the pad is scaffolding.
