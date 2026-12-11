---
title: A signed halfword guard copy fills an SN64 branch delay slot
kind: finding
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-11
---

A 267-instruction N64 display-list builder has two alternate vertex loops.
One narrows a count to a byte, exits on zero, and uses a separate bound inside
the loop. The target has `andi v0,count,255; beqz v0,done; move t0,v0`. The
bound is copied in the branch delay slot.

- A selector declaration after two statements made the original C frontend
  reject the source. The app's C++ fallback compiled it to score 100 with
  eight register differences and two reordered rows. Moving that declaration
  to the start of its block and retaining its assignment restored the C
  frontend. The score held at 100, now with only an extra NOP in the guarded
  loop and the resulting backward-branch displacement. Check the complete
  diff when a frontend change ties the previous score.
- The C near-match declared the bound within the guard body and assigned it
  from the tested word. Declare a separate 32-bit unsigned bound before the
  test, and copy before the test through a signed halfword:
  `tested = count & 255; bound = (s16)tested; if (tested) { ... }`.
  The cast is value-preserving over 0–255. It makes the compiler retain the
  move and fill the delay slot, removing the NOP. The original-profile linked
  app judge recorded 100→0.
- A plain early copy and changes to goto or switch placement failed to
  eliminate the NOP. A byte-width bound gave score 105 by filling the delay
  slot with a move to a different register and emitting an extra byte mask
  immediately afterward. Unsigned byte or unsigned halfword casts into the
  wide bound scored 200. The alternate assembler scored 100 on the same C
  near-match.

The linked judge measured one function across these source variants. The
near-match's captured normal C object agreed with a separately assembled C
frontend output around the packet head and guard. Direct C compilation of
the same preprocessed input with and without `-da` produced the same assembly
apart from the recorded option comment. The earlier case-load and buffer-store
fences described in [the separate allocation finding](byte-selector-fence-weight.md)
remain in the exact source, along with the value-preserving signed cast.
