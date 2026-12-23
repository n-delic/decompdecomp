---
title: old_agbcc handle resolve: clear the result, read it volatile
kind: function
compiler: old_agbcc -mthumb-interwork -O2 and -O1
evidence: verified
date: 2026-12-23
---

Small GBA functions that resolve a u16 heap handle through a `static inline` helper (`ldr r1; ldr r0; ldr r1, [r1];
ldr r0, [r0]; cmp r1, #0; beq; ldrh r1, [r1]; adds r1, r1, r0`) and then copy the result (`adds r0, r1, #0x0`) before
using it. Ours read through the helper's register and lacked the copy.

Source changes that made them exact (app judge):

- A 20-instruction flag setter: `Obj *o = 0; o = resolve_entry(...); ((volatile Obj *)o)->m18->flags |= 0x10;`
  under `-O1` for that function (725 -> 0). Either edit alone stayed at 725. Under `-O2` the same source scored 10.
- A 30-instruction comparison of two objects' fields: the same two edits (390 -> 20), then a dead
  `if ((u32)entry & 0x10000) entry = 0;` after the handle load in the helper (20 -> 0, `-O2`).
- A 20-instruction null-checked getter (`adds r0, r1, #0; cmp r0, #0; bne; movs r0, #0; b`): the test and load in a
  second `static inline` helper that takes the `u16 *` and casts it to the record type, under `-O1` (725 -> 0).

Rule `thumb_resolve_result_zeroed_volatile` (decomp-repair) makes the first two edits; `thumb_handle_resolve_bit16_guard`
adds the dead test. The second getter helper is on the repair list.

Failed: self-assigning the result in one function (530), the mask alone, a volatile read alone, and `return o` to force
the copy (245, copies at the end). `-O2` with agbcc instead of old_agbcc pushes `lr`.
