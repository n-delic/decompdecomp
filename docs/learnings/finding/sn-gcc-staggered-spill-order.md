---
title: Staggered declaration moves recover two spill slots in an exact SN GCC frame
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-14
---

In a large N64 renderer, a scratch candidate had the target's `0x190` frame and
the expected entry registers. The first difference was an entry payload pointer
stored eight bytes below its target stack slot. A later vertex-buffer pointer
had the same displacement.

Two declaration-only moves fixed the offsets independently. Moving a live
`u16` texture coordinate ahead of the payload pointer declaration moved the
payload spill from `0xf4($sp)` to `0xfc($sp)`. The vertex-buffer spill stayed at
`0x134($sp)`. Moving a live `u8` alpha declaration after the already-correct
entry declarations and ahead of the vertex-buffer declaration then moved that
spill from `0x134($sp)` to `0x13c($sp)`. The frame stayed `0x190` throughout.

The isolated linked-byte judge scored the three scratch candidates 87535,
87048, and 87025. Their first differing aligned row advanced from 20 to 70
to 303. The last candidate had 308 equal rows among the first 310. The app's
global best was 59668 throughout the experiment.

When nearby groups of spill offsets differ by the same amount, use the
compiler's allocation and reload output to find a live pseudo whose spill is
on the wrong side of the first bad slot. Here, the byte load from `0x13f($sp)`
widened the alpha pseudo in the local allocation dump. That identified the
specific byte declaration to try moving into the earlier slot group. Judge
the already-correct slots again after each move. Moving alpha ahead of the
payload declaration gave the payload the wrong offset again. Moving the
vertex-buffer declaration past unrelated later declarations left its slot
unchanged.

On these two seeds, `declaration_front` and `byte_spill_declaration_order`
generated candidates. The observed declaration moves were absent from both
proposal sets. This records one allocation outcome from this compiler and flag set.
